"""Starting diagnosis list for a surgical oncology clinic (Arabic - English), grouped by organ,
plus every diagnosis already written on existing patients (group "أخرى").
The admin can edit, reorder or hide entries later."""
from django.db import migrations

SEED = {
    "BREAST": [
        "سرطان الثدي - Breast carcinoma",
        "كتلة بالثدي تحت التقييم - Breast mass (under evaluation)",
        "ورم ليفي غدي بالثدي - Fibroadenoma",
        "ورم فيلودس - Phyllodes tumor",
    ],
    "ENDOCRINE": [
        "سرطان الغدة الدرقية الحليمي - Papillary thyroid carcinoma",
        "سرطان الغدة الدرقية الجريبي - Follicular thyroid carcinoma",
        "عقدة بالغدة الدرقية - Thyroid nodule",
        "تضخم الغدة الدرقية متعدد العقد - Multinodular goiter",
        "ورم الغدة النكفية - Parotid tumor",
        "ورم الغدة الكظرية - Adrenal tumor",
    ],
    "GI": [
        "سرطان المريء - Esophageal carcinoma",
        "سرطان المعدة - Gastric carcinoma",
        "ورم GIST - Gastrointestinal stromal tumor",
        "سرطان القولون - Colon carcinoma",
        "سرطان المستقيم - Rectal carcinoma",
        "سرطان الشرج - Anal carcinoma",
        "سرطان البنكرياس - Pancreatic carcinoma",
        "سرطان الكبد - Hepatocellular carcinoma",
        "ثانويات بالكبد - Liver metastases",
        "سرطان المرارة - Gallbladder carcinoma",
        "سرطان القنوات المرارية - Cholangiocarcinoma",
    ],
    "SKIN_SOFT": [
        "ساركوما الأنسجة الرخوة - Soft tissue sarcoma",
        "سرطان الجلد القاعدي - Basal cell carcinoma",
        "سرطان الجلد الحرشفي - Squamous cell carcinoma (skin)",
        "الميلانوما - Melanoma",
        "ورم دهني - Lipoma",
    ],
    "OTHER": [
        "ليمفوما - Lymphoma",
        "تضخم الغدد الليمفاوية - Lymphadenopathy",
        "ورم المبيض - Ovarian tumor",
        "ورم خلف الغشاء البريتوني - Retroperitoneal tumor",
        "ورم غير معروف المصدر - Carcinoma of unknown primary",
        "تحت التشخيص - Under evaluation",
    ],
}


def seed(apps, schema_editor):
    Diagnosis = apps.get_model("patients", "Diagnosis")
    Patient = apps.get_model("patients", "Patient")
    for category, names in SEED.items():
        for order, name in enumerate(names, start=1):
            Diagnosis.objects.get_or_create(name=name, defaults={"category": category, "sort_order": order * 10})
    for name in Patient.objects.exclude(tumor_type="").values_list("tumor_type", flat=True).distinct():
        Diagnosis.objects.get_or_create(name=name.strip()[:200], defaults={"category": "OTHER", "sort_order": 500})


class Migration(migrations.Migration):

    dependencies = [
        ('patients', '0006_exam_sheet_diagnosis_list'),
    ]

    operations = [
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
