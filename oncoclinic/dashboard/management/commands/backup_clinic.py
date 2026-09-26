"""Back up the database and uploaded files into one dated .zip in settings.BACKUP_DIR.

python manage.py backup_clinic           # always make a backup
python manage.py backup_clinic --daily   # skip if one was already made today (used by run_clinic.bat)

Uses SQLite's online backup API, so it is safe while the server is running.
"""
import sqlite3
import tempfile
import zipfile
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.utils import timezone

PREFIX = "qutb-clinic-backup-"


class Command(BaseCommand):
    help = "Back up the database and attachments to BACKUP_DIR (keeps the newest BACKUP_KEEP files)."

    def add_arguments(self, parser):
        parser.add_argument("--daily", action="store_true", help="Skip if a backup from today already exists.")

    def handle(self, *args, **options):
        if connection.vendor != "sqlite":
            raise CommandError("backup_clinic handles SQLite only; use the database's own backup tools.")

        backup_dir = Path(settings.BACKUP_DIR)
        backup_dir.mkdir(parents=True, exist_ok=True)
        now = timezone.localtime()
        if options["daily"] and any(backup_dir.glob(f"{PREFIX}{now:%Y-%m-%d}_*.zip")):
            self.stdout.write(f"Today's backup already exists in {backup_dir}")
            return

        target = backup_dir / f"{PREFIX}{now:%Y-%m-%d_%H%M}.zip"
        media_root = Path(settings.MEDIA_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            db_copy = Path(tmp) / "db.sqlite3"
            connection.ensure_connection()
            dest = sqlite3.connect(db_copy)
            with dest:
                connection.connection.backup(dest)  # the live sqlite3 connection Django uses
            dest.close()

            files = 0
            with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.write(db_copy, "db.sqlite3")
                if media_root.exists():
                    for f in media_root.rglob("*"):
                        if f.is_file():
                            zf.write(f, Path("media") / f.relative_to(media_root))
                            files += 1

        backups = sorted(backup_dir.glob(f"{PREFIX}*.zip"))
        for old in backups[:-settings.BACKUP_KEEP]:
            old.unlink()

        size_mb = target.stat().st_size / 1_048_576
        self.stdout.write(self.style.SUCCESS(
            f"Backup saved: {target} ({size_mb:.1f} MB, {files} attachments). Keeping the newest {settings.BACKUP_KEEP}."
        ))
