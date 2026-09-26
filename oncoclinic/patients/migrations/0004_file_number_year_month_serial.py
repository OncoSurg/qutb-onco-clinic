"""Renumber patients to year-month-serial (26-9-0001), serial restarting every month,
in registration order. Replaces the 26-0001 format from 0003."""
from django.db import migrations
from django.utils import timezone


def renumber(apps, schema_editor):
    Patient = apps.get_model("patients", "Patient")
    patients = list(Patient.objects.order_by("created_at", "id"))
    # First move everyone to a temporary number so new numbers can't clash with old ones
    for p in patients:
        p.file_number = f"tmp-{p.pk}"
        p.save(update_fields=["file_number"])
    counters = {}
    for p in patients:
        local = timezone.localtime(p.created_at)
        key = (local.year, local.month)
        counters[key] = counters.get(key, 0) + 1
        p.file_number = f"{local.year % 100:02d}-{local.month}-{counters[key]:04d}"
        p.save(update_fields=["file_number"])


class Migration(migrations.Migration):

    dependencies = [
        ('patients', '0003_renumber_file_numbers'),
    ]

    operations = [
        migrations.RunPython(renumber, migrations.RunPython.noop),
    ]
