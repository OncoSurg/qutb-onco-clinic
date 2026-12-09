from django.db import migrations, models

FINDINGS = {
    "BREAST": ["no palpable masses", "breast mass Rt", "breast mass Lt", "axillary LN", "nipple discharge",
               "skin changes", "nipple retraction"],
    "ENDOCRINE": ["thyroid nodule", "MNG", "cervical LN", "moves with swallowing"],
    "ANORECTAL": ["2nd degree piles", "3rd degree piles", "4th degree piles", "anal fissure",
                  "perianal fistula", "perianal abscess"],
    "HERNIA": ["reducible", "irreducible", "cough impulse +ve", "para-umbilical hernia", "inguinal hernia Rt",
               "inguinal hernia Lt", "incisional hernia"],
    "ABDOMEN": ["soft lax abdomen", "no tenderness", "RUQ tenderness", "Murphy +ve", "palpable mass"],
    "GI": ["abdominal mass", "PR: mass", "PR: free"],
    "SKIN_SOFT": ["lipoma", "sebaceous cyst", "subcutaneous swelling", "pilonidal sinus"],
    "VASCULAR": ["varicose veins", "diabetic foot ulcer", "absent distal pulsations"],
    "GYN": ["pelvic mass", "ovarian cyst"],
    "": ["free", "no lymph nodes", "wound healthy", "wound seroma", "wound infection"],
}

TESTS = {
    "BREAST": ["US breast", "core biopsy", "Mammogram"],
    "ENDOCRINE": ["US neck", "TSH, FT3, FT4"],
    "GI": ["colonoscopy", "upper endoscopy", "CEA"],
    "ABDOMEN": ["US abdomen", "CT abdomen/pelvis with contrast"],
    "ANORECTAL": ["proctoscopy"],
    "GYN": ["transvaginal US", "CA 125"],
    "": ["FNAC", "biopsy", "CT chest/abdomen/pelvis"],
}


def seed(apps, schema_editor):
    HistoryPhrase = apps.get_model("patients", "HistoryPhrase")
    for field, table in (("findings", FINDINGS), ("requested_tests", TESTS)):
        for category, texts in table.items():
            for text in texts:
                phrase, created = HistoryPhrase.objects.get_or_create(
                    field=field, text=text, defaults={"is_seed": True, "category": category})
                if not created and category and phrase.category == "":
                    phrase.category = category
                    phrase.save(update_fields=["category"])


class Migration(migrations.Migration):

    dependencies = [
        ("patients", "0023_village"),
    ]

    operations = [
        migrations.AlterField(
            model_name="historyphrase",
            name="field",
            field=models.CharField(choices=[('present_history', 'الشكوى والتاريخ المرضي'), ('chronic_diseases', 'الأمراض المزمنة'), ('allergies', 'الحساسية'), ('current_medications', 'الأدوية الحالية'), ('family_cancer_history', 'التاريخ العائلي'), ('requested_tests', 'الفحوصات المطلوبة'), ('findings', 'الفحص السريري')], max_length=30, verbose_name="الخانة"),
        ),
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
