import sqlite3
import tempfile
import zipfile
from datetime import date
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase, TransactionTestCase, override_settings

from accounts.models import User
from patients.models import Patient


class ProtectedMediaTests(TestCase):
    """Uploaded patient files must never be reachable without the right login."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.media = tempfile.TemporaryDirectory()
        root = Path(cls.media.name)
        (root / "patients" / "ONC-000001" / "attachments").mkdir(parents=True)
        (root / "patients" / "ONC-000001" / "attachments" / "ct.pdf").write_bytes(b"%PDF-1.4 scan")
        (root / "secret.txt").write_text("outside any known folder")
        cls.override = override_settings(MEDIA_ROOT=root)
        cls.override.enable()

    @classmethod
    def tearDownClass(cls):
        cls.override.disable()
        cls.media.cleanup()
        super().tearDownClass()

    @classmethod
    def setUpTestData(cls):
        cls.reception = User.objects.create_user("rec", password="x", role=User.Role.RECEPTION)
        cls.accountant = User.objects.create_user("acc", password="x", role=User.Role.ACCOUNTANT)

    URL = "/media/patients/ONC-000001/attachments/ct.pdf"

    def test_anonymous_is_sent_to_login(self):
        response = self.client.get(self.URL)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response["Location"])

    def test_clinical_role_can_open(self):
        self.client.force_login(self.reception)
        response = self.client.get(self.URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), b"%PDF-1.4 scan")
        self.assertEqual(response["Cache-Control"], "private, no-store")
        response.close()

    def test_accountant_cannot_open_medical_files(self):
        self.client.force_login(self.accountant)
        self.assertEqual(self.client.get(self.URL).status_code, 403)

    def test_unknown_folder_and_traversal_blocked(self):
        self.client.force_login(self.reception)
        self.assertEqual(self.client.get("/media/secret.txt").status_code, 403)
        for sneaky in ("/media/patients/../secret.txt", "/media/patients/%2e%2e/secret.txt",
                       "/media/patients/..%2fsecret.txt", "/media/patients/../../settings.py"):
            with self.subTest(url=sneaky):
                self.assertIn(self.client.get(sneaky).status_code, (403, 404))
        self.assertEqual(self.client.get("/media/patients/ONC-000001/missing.pdf").status_code, 404)


class BackupTests(TransactionTestCase):
    # Not TestCase: its wrapping transaction keeps a write lock that SQLite's backup would wait on forever.
    # In real use the backup command runs in autocommit, like this test.
    def test_backup_contains_database_and_attachments(self):
        Patient.objects.create(full_name="مريض نسخة", national_id="29901011234567",
                               birth_date=date(1999, 1, 1), gender="M", phone="01000000077")
        with tempfile.TemporaryDirectory() as media, tempfile.TemporaryDirectory() as backups:
            (Path(media) / "patients").mkdir()
            (Path(media) / "patients" / "scan.jpg").write_bytes(b"jpeg")
            with override_settings(MEDIA_ROOT=Path(media), BACKUP_DIR=Path(backups), BACKUP_KEEP=30):
                call_command("backup_clinic", stdout=StringIO())
                out = StringIO()
                call_command("backup_clinic", "--daily", stdout=out)  # second run today: skipped
                self.assertIn("already exists", out.getvalue())

            zips = list(Path(backups).glob("qutb-clinic-backup-*.zip"))
            self.assertEqual(len(zips), 1)
            with zipfile.ZipFile(zips[0]) as zf, tempfile.TemporaryDirectory() as out_dir:
                self.assertIn("media/patients/scan.jpg", zf.namelist())
                zf.extract("db.sqlite3", out_dir)
                db = sqlite3.connect(Path(out_dir) / "db.sqlite3")
                names = [r[0] for r in db.execute("SELECT full_name FROM patients_patient")]
                db.close()
            self.assertIn("مريض نسخة", names)
