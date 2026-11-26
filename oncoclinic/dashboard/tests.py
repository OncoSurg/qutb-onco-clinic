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


class StatisticsTests(TestCase):
    """September 2026: 3 new patients (2 from Dr. Kamal, 1 unreferred), one of Dr. Kamal's
    patients operated; August: 1 patient. Visits in September: 3 completed, 1 no-show, 1 cancelled."""

    @classmethod
    def setUpTestData(cls):
        from datetime import datetime, time as dtime
        from decimal import Decimal
        from django.utils import timezone
        from followups.models import FollowUp
        from surgeries.models import Surgery, SurgeryType

        def at(d, h=10):
            return timezone.make_aware(datetime.combine(d, dtime(h, 0)))

        cls.admin = User.objects.create_user("adm", password="x", role=User.Role.ADMIN)
        cls.doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR, first_name="د. أحمد")
        cls.reception = User.objects.create_user("rec", password="x", role=User.Role.RECEPTION)
        cls.accountant = User.objects.create_user("acc", password="x", role=User.Role.ACCOUNTANT)

        def patient(n, created, **extra):
            p = Patient.objects.create(full_name=f"مريض {n}", national_id=f"2800101{n:07d}",
                                       birth_date=date(1960, 1, 1), gender="F", phone=f"0100000{n:04d}", **extra)
            Patient.objects.filter(pk=p.pk).update(created_at=at(created), registered_on=created)
            return p

        a = patient(1, date(2026, 9, 2), tumor_type="سرطان الثدي", area="الواسطى", referring_doctor="د. كمال")
        patient(2, date(2026, 9, 10), tumor_type="سرطان الثدي", area="الواسطى", referring_doctor="د. كمال")
        patient(3, date(2026, 9, 20), tumor_type="سرطان القولون", area="ببا")
        patient(4, date(2026, 8, 15), tumor_type="سرطان المعدة", area="ناصر", referring_doctor="د. كمال")

        stype = SurgeryType.objects.create(name="استئصال الثدي", default_price=Decimal("1000"))
        Surgery.objects.create(patient=a, surgery_type=stype, date=at(date(2026, 9, 12)), lead_surgeon=cls.doctor,
                               anesthesia_type="GENERAL", duration_minutes=90, outcome="ناجحة")
        for day, status in ((3, "COMPLETED"), (3, "COMPLETED"), (4, "COMPLETED"), (5, "NO_SHOW"), (6, "CANCELLED")):
            FollowUp.objects.create(patient=a, doctor=cls.doctor, scheduled_at=at(date(2026, 9, day)), status=status)

    def stats(self, **params):
        from billing.reports import parse_period
        from .stats import build_stats
        return build_stats(parse_period(params))

    def test_numbers_for_the_month(self):
        s = self.stats(period="month", month="2026-09")
        self.assertEqual(s["summary"]["patients_new"], 3)
        self.assertEqual(s["summary"]["patients_total"], 4)
        self.assertEqual(s["summary"]["surgeries"], 1)
        as_dict = lambda rows: {r["label"]: r["count"] for r in rows}
        self.assertEqual(as_dict(s["diagnosis"]), {"سرطان الثدي": 2, "سرطان القولون": 1})
        self.assertEqual(as_dict(s["areas"]), {"الواسطى": 2, "ببا": 1})
        self.assertEqual(as_dict(s["surgeries"]["by_type"]), {"استئصال الثدي": 1})
        self.assertEqual(as_dict(s["surgeries"]["by_surgeon"]), {"د. أحمد": 1})
        kamal = next(r for r in s["referrals"] if r["label"] == "د. كمال")
        self.assertEqual((kamal["count"], kamal["operated"], kamal["operated_pct"]), (2, 1, 50))
        self.assertEqual(next(r for r in s["referrals"] if r["label"] == "غير محدد")["count"], 1)

        r = s["rates"]
        self.assertEqual((r["visits_held"], r["working_days"], r["visits_per_day"]), (3, 2, 1.5))
        self.assertEqual((r["attendance_pct"], r["no_show_pct"], r["cancelled_pct"]), (75, 25, 20))
        self.assertEqual((r["surgery_conversion_pct"], r["days_to_surgery"]), (33, 10))
        self.assertEqual(len(s["patients"]["trend"]), 30)  # one row per day of September

    def test_year_and_all_periods(self):
        year = self.stats(period="year", year="2026")
        self.assertEqual(year["summary"]["patients_new"], 4)
        self.assertTrue(year["patients"]["trend_monthly"])
        self.assertEqual(len(year["patients"]["trend"]), 12)
        everything = self.stats(period="all")
        self.assertEqual(everything["summary"]["patients_new"], 4)

    def test_access_and_excel(self):
        from io import BytesIO
        from openpyxl import load_workbook
        for user, code in ((self.admin, 200), (self.doctor, 200), (self.reception, 403), (self.accountant, 403)):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertEqual(self.client.get("/statistics/?period=month&month=2026-09").status_code, code)
        self.client.force_login(self.doctor)
        page = self.client.get("/statistics/?period=month&month=2026-09").content.decode()
        for text in ("سرطان الثدي", "الواسطى", "د. كمال", "75%"):
            self.assertIn(text, page)
        self.assertNotIn("مريض 1", page)  # aggregates only, no patient names
        response = self.client.get("/statistics/excel/?period=month&month=2026-09")
        wb = load_workbook(BytesIO(response.content))
        self.assertIn("الأطباء المحولون", wb.sheetnames)
        self.assertTrue(wb["الملخص"].sheet_view.rightToLeft)

    def test_patient_form_offers_suggestions(self):
        self.client.force_login(self.admin)
        page = self.client.get("/patients/new/").content.decode()
        self.assertIn('list="id_area-options"', page)
        self.assertIn('<option value="الفشن">', page)      # default district
        self.assertIn('<option value="د. كمال">', page)     # referring doctor already used

    def test_scheduled_surgery_not_counted_as_operated_and_all_covers_it(self):
        from datetime import datetime, time as dtime, timedelta
        from django.utils import timezone
        from surgeries.models import Surgery, SurgeryType
        future = timezone.now() + timedelta(days=40)
        p2 = Patient.objects.get(full_name="مريض 2")
        Surgery.objects.create(patient=p2, surgery_type=SurgeryType.objects.get(), date=future,
                               lead_surgeon=self.doctor, anesthesia_type="GENERAL", duration_minutes=60)
        s = self.stats(period="month", month="2026-09")
        kamal = next(r for r in s["referrals"] if r["label"] == "د. كمال")
        self.assertEqual(kamal["operated"], 1)  # the scheduled one doesn't count yet
        everything = self.stats(period="all")
        self.assertEqual(everything["summary"]["surgeries"], 2)  # done + scheduled
        self.assertEqual(everything["period"].end, timezone.localtime(future).date())

    def test_surgery_without_lead_surgeon_does_not_break_statistics(self):
        # lead_surgeon is SET_NULL: a deleted account (or none chosen) used to crash the page (500)
        from surgeries.models import Surgery
        Surgery.objects.update(lead_surgeon=None)
        s = self.stats(period="all")
        self.assertEqual([r["label"] for r in s["surgeries"]["by_surgeon"]], ["غير محدد"])
        self.client.force_login(self.doctor)
        self.assertEqual(self.client.get("/statistics/", {"period": "all"}).status_code, 200)


class TodayListTests(TestCase):
    """Dashboard: one list of today's patients, each with their state beside the name."""

    def test_each_patient_shows_their_state_in_order(self):
        from datetime import timedelta
        from django.utils import timezone
        from followups.models import FollowUp
        doctor = User.objects.create_user("doc2", password="x", role=User.Role.DOCTOR)
        now = timezone.now()
        rows = [("مريض متأخر", "SCHEDULED", now - timedelta(minutes=40)),
                ("مريض خلص", "COMPLETED", now - timedelta(hours=2)),
                ("مريض مع الطبيب", "IN_CONSULTATION", now - timedelta(minutes=20)),
                ("مريض منتظر", "CHECKED_IN", now - timedelta(minutes=10)),
                ("مريض ماجاش", "NO_SHOW", now - timedelta(hours=1))]
        for i, (name, status, when) in enumerate(rows):
            p = Patient.objects.create(full_name=name, phone=f"0100000{i:04d}")
            FollowUp.objects.create(patient=p, doctor=doctor, scheduled_at=when, status=status,
                                    checked_in_at=now - timedelta(minutes=5) if status == "CHECKED_IN" else None)
        self.client.force_login(doctor)
        page = self.client.get("/").content.decode()
        order = ["مريض مع الطبيب", "مريض منتظر", "مريض متأخر", "مريض خلص", "مريض ماجاش"]
        self.assertEqual(sorted(order, key=page.index), order)
        for label in ("مع الطبيب", "في الانتظار", "متأخر · لم يحضر بعد", "تم الكشف", "لم يحضر"):
            self.assertIn(label, page)
        self.assertNotIn("غرفة الانتظار", page)   # the separate boxes are gone


class OnePageViewsTests(TestCase):
    """Day / week / month on the one page; the old schedule address opens it."""

    def test_views(self):
        from datetime import timedelta
        from django.utils import timezone
        from django.urls import reverse
        from followups.models import FollowUp
        doctor = User.objects.create_user("doc3", password="x", role=User.Role.DOCTOR)
        accountant = User.objects.create_user("acc3", password="x", role=User.Role.ACCOUNTANT)
        p = Patient.objects.create(full_name="مريض الشهر", phone="01000000099")
        when = timezone.now() + timedelta(days=2)
        FollowUp.objects.create(patient=p, doctor=doctor, scheduled_at=when)
        self.client.force_login(doctor)
        day = timezone.localtime(when).date().isoformat()
        week = self.client.get("/", {"view": "week", "date": day}).content.decode()
        self.assertIn("مريض الشهر", week)
        month = self.client.get("/", {"view": "month", "date": day})
        cell = next(c for w in month.context["weeks"] for c in w if c["date"].isoformat() == day)
        self.assertEqual(cell["booked"], 1)
        other_day = self.client.get("/", {"view": "day", "date": day}).content.decode()
        self.assertIn("مريض الشهر", other_day)
        self.assertRedirects(self.client.get(reverse("followups:schedule"), {"view": "week"}), "/?view=week",
                             fetch_redirect_response=False)
        self.client.force_login(accountant)                 # no schedule: always today's page
        self.assertEqual(self.client.get("/", {"view": "month"}).context["view"], "day")


class StatisticsLayoutTests(TestCase):
    """«غير محدد» comes last and doesn't set the bar scale; one-bar charts and attendance rates
    with nothing booked are left out of the page."""

    def test_blank_last_and_one_bar_charts_hidden(self):
        from django.urls import reverse
        from billing.reports import parse_period
        from .stats import bars, build_stats
        rows = bars([("", 99), ("سرطان الثدي", 3), ("فتق", 1)])
        self.assertEqual([r["label"] for r in rows], ["سرطان الثدي", "فتق", "غير محدد"])
        self.assertEqual((rows[0]["width"], rows[-1]["width"]), (100, 100))
        doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR)
        Patient.objects.create(full_name="أ", referring_doctor="")
        Patient.objects.create(full_name="ب", referring_doctor="د. كمال")
        refs = build_stats(parse_period({"period": "all"}))["referrals"]
        self.assertEqual([r["label"] for r in refs], ["د. كمال", "غير محدد"])
        self.client.force_login(doctor)
        page = self.client.get(reverse("statistics"), {"period": "all"}).content.decode()
        for hidden in ("العمليات حسب الجراح الرئيسي", "نتيجة العمليات", "نسبة الحضور", "حسب حالة المريض"):
            self.assertNotIn(hidden, page)
        for shown in ("المرضى الجدد حسب التشخيص", "الأطباء المحوِّلون", "معدلات العيادة"):
            self.assertIn(shown, page)
        self.assertLess(page.index("المرضى الجدد حسب"), page.index("معدلات العيادة"))
