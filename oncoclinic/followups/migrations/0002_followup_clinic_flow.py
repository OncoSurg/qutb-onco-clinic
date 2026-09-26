from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("followups", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="followup",
            name="status",
            field=models.CharField(
                choices=[
                    ("SCHEDULED", "مجدولة"),
                    ("CHECKED_IN", "حضر - في الانتظار"),
                    ("IN_CONSULTATION", "مع الطبيب"),
                    ("COMPLETED", "تمت"),
                    ("CANCELLED", "ملغاة"),
                    ("NO_SHOW", "لم يحضر"),
                ],
                default="SCHEDULED",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="followup",
            name="checked_in_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="وقت الحضور"),
        ),
    ]
