from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("patients", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="patient",
            name="treating_oncologist",
            field=models.CharField(blank=True, max_length=200, verbose_name="طبيب الأورام المعالج"),
        ),
        migrations.AddField(
            model_name="patient",
            name="treating_center",
            field=models.CharField(blank=True, max_length=200, verbose_name="المستشفى / المركز المعالج"),
        ),
        migrations.AddField(
            model_name="patient",
            name="chemotherapy_given",
            field=models.TextField(
                blank=True,
                help_text="البروتوكول، عدد الجرعات، التواريخ، الاستجابة أو المضاعفات",
                verbose_name="العلاج الكيماوي المُعطى",
            ),
        ),
        migrations.AddField(
            model_name="patient",
            name="radiotherapy_given",
            field=models.TextField(
                blank=True,
                help_text="الموضع، الجرعة / عدد الجلسات (مثال: 50 Gy / 25#)، التواريخ، المركز",
                verbose_name="العلاج الإشعاعي المُعطى",
            ),
        ),
    ]
