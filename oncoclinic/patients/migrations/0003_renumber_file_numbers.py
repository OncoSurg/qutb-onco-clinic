"""Renumber existing patients from ONC-000001 to the year-based format: 26-0001, 26-0002, ...

Each patient gets the year of their registration date and a serial in registration order.
Stored attachment paths keep their old folder name; only the displayed number changes.
"""
from django.db import migrations
from django.utils import timezone


def renumber(apps, schema_editor):
    Patient = apps.get_model("patients", "Patient")
    counters = {}
    for patient in Patient.objects.order_by("created_at", "id"):
        year = timezone.localtime(patient.created_at).year
        counters[year] = counters.get(year, 0) + 1
        patient.file_number = f"{year % 100:02d}-{counters[year]:04d}"
        patient.save(update_fields=["file_number"])


class Migration(migrations.Migration):

    dependencies = [
        ('patients', '0002_patient_oncology_treatment'),
    ]

    operations = [
        # Old numbers (ONC-…) can't be restored automatically, so going back is a no-op
        migrations.RunPython(renumber, migrations.RunPython.noop),
    ]
