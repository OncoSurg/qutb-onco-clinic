"""Diagnosis list, second edition: general surgery groups (gallbladder/appendix, hernia,
anorectal, vascular, emergencies) and more surgical-oncology entries.
Entries that already exist (or that the admin renamed/hid) are left untouched."""
from django.db import migrations, models

SEED = {
    "BREAST": [
        "سرطان الثدي الموضعي - DCIS (Ductal carcinoma in situ)",
        "سرطان الثدي الالتهابي - Inflammatory breast cancer",
        "سرطان ثدي عائد - Recurrent breast cancer",
        "سرطان الثدي عند الرجال - Male breast cancer",
        "مرض باجيت للحلمة - Paget disease of the nipple",
        "ورم حليمي داخل القنوات - Intraductal papilloma",
        "كيس بالثدي - Breast cyst",
        "التغيرات الليفية الكيسية بالثدي - Fibrocystic breast changes",
        "إفرازات من الحلمة - Nipple discharge",
        "التهاب الثدي - Mastitis",
        "خراج الثدي - Breast abscess",
        "تثدي الرجال - Gynecomastia",
    ],
    "ENDOCRINE": [
        "سرطان الغدة الدرقية النخاعي - Medullary thyroid carcinoma",
        "سرطان الغدة الدرقية اللاتمايزي - Anaplastic thyroid carcinoma",
        "تضخم الغدة الدرقية البسيط - Simple goiter",
        "تضخم الغدة الدرقية السام - Toxic goiter",
        "مرض جريفز - Graves disease",
        "ورم الغدة الجار درقية - Parathyroid adenoma",
        "ورم الغدة تحت الفك - Submandibular gland tumor",
        "ورم القواتم - Pheochromocytoma",
        "سرطان الفم واللسان - Oral cavity carcinoma",
        "كيس القناة الدرقية اللسانية - Thyroglossal duct cyst",
        "كيس خيشومي - Branchial cyst",
        "تضخم الغدد الليمفاوية بالرقبة - Cervical lymphadenopathy",
    ],
    "GI": [
        "ورم الأمبولا - Periampullary carcinoma",
        "كيس بالبنكرياس - Pancreatic cystic lesion",
        "ورم عصبي صماوي - Neuroendocrine tumor",
        "ورم الأمعاء الدقيقة - Small bowel tumor",
        "بوليبات القولون - Colonic polyps",
        "ورم كبدي حميد - Benign liver tumor (hemangioma / adenoma)",
        "ثانويات بالغشاء البريتوني - Peritoneal carcinomatosis",
        "انسداد معوي بسبب ورم - Malignant bowel obstruction",
    ],
    "SKIN_SOFT": [
        "كيس دهني - Sebaceous cyst",
        "كيس جلداني - Dermoid cyst",
        "ورم ليفي عصبي - Neurofibroma",
        "ورم وعائي - Hemangioma",
        "ورم ليفي عدواني - Desmoid tumor",
        "كيلويد - Keloid",
        "زوائد جلدية - Skin tags",
        "خراج - Abscess",
        "جمرة - Carbuncle",
        "التهاب خلوي - Cellulitis",
        "الظفر الغائر - Ingrown toenail",
    ],
    "ABDOMEN": [
        "حصوات المرارة - Gallstones (Cholelithiasis)",
        "التهاب المرارة الحاد - Acute cholecystitis",
        "التهاب المرارة المزمن - Chronic calculous cholecystitis",
        "بوليب بالمرارة - Gallbladder polyp",
        "حصوات القناة المرارية - Choledocholithiasis (CBD stones)",
        "التهاب الزائدة الدودية الحاد - Acute appendicitis",
        "كتلة أو خراج الزائدة - Appendicular mass / abscess",
        "التهاب البنكرياس - Pancreatitis",
        "كيس مائي بالكبد - Hydatid cyst of the liver",
        "خراج بالكبد - Liver abscess",
        "فتق الحجاب الحاجز وارتجاع المريء - Hiatus hernia / GERD",
        "قرحة المعدة أو الاثنى عشر - Peptic ulcer",
        "تضخم الطحال - Splenomegaly",
        "السمنة المفرطة - Morbid obesity",
        "ألم بالبطن تحت التشخيص - Abdominal pain (under evaluation)",
    ],
    "HERNIA": [
        "فتق إربي - Inguinal hernia",
        "فتق إربي بالجهتين - Bilateral inguinal hernia",
        "فتق إربي مختنق - Obstructed / strangulated inguinal hernia",
        "فتق فخذي - Femoral hernia",
        "فتق سري - Umbilical hernia",
        "فتق جانب السرة - Paraumbilical hernia",
        "فتق شرسوفي - Epigastric hernia",
        "فتق جراحي - Incisional hernia",
        "فتق متكرر - Recurrent hernia",
        "تباعد عضلات البطن - Divarication of recti",
        "قيلة مائية - Hydrocele",
        "دوالي الخصية - Varicocele",
        "خصية معلقة - Undescended testis",
    ],
    "ANORECTAL": [
        "البواسير - Hemorrhoids",
        "الشرخ الشرجي - Anal fissure",
        "الناسور الشرجي - Anal fistula",
        "خراج حول الشرج - Perianal abscess",
        "الناسور العصعصي - Pilonidal sinus",
        "هبوط المستقيم - Rectal prolapse",
        "زوائد جلدية حول الشرج - Perianal skin tags",
        "ثآليل حول الشرج - Perianal warts",
    ],
    "VASCULAR": [
        "دوالي الساقين - Varicose veins",
        "قرحة وريدية بالساق - Venous leg ulcer",
        "جلطة الأوردة العميقة - Deep vein thrombosis",
        "القدم السكري - Diabetic foot",
        "غرغرينا - Gangrene",
        "قصور الشرايين الطرفية - Peripheral arterial disease",
        "الوذمة الليمفاوية - Lymphedema",
    ],
    "EMERGENCY": [
        "انسداد معوي - Intestinal obstruction",
        "انثقاب بالمعدة أو الأمعاء - Perforated viscus",
        "التهاب بريتوني - Peritonitis",
        "نزيف بالجهاز الهضمي - GI bleeding",
        "إصابات البطن - Abdominal trauma",
        "جروح قطعية - Cut wounds / lacerations",
        "التواء الخصية - Testicular torsion",
        "جسم غريب - Foreign body",
    ],
    "OTHER": [
        "ورم بالرئة - Lung tumor",
        "ورم بالكلى - Renal tumor",
        "ورم الخصية - Testicular tumor",
        "ثانويات بالعظام - Bone metastases",
        "ورم عائد - Recurrent malignancy",
        "متابعة بعد علاج ورم - Follow-up after cancer treatment",
    ],
}


def seed(apps, schema_editor):
    Diagnosis = apps.get_model("patients", "Diagnosis")
    for category, names in SEED.items():
        # after the first edition's entries (sort_order 10..110) in the same group
        for order, name in enumerate(names, start=1):
            Diagnosis.objects.get_or_create(name=name, defaults={"category": category, "sort_order": 200 + order * 10})


class Migration(migrations.Migration):

    dependencies = [
        ('patients', '0008_patient_oncology_fields'),
    ]

    operations = [
        migrations.AlterField(
            model_name='diagnosis',
            name='category',
            field=models.CharField(choices=[('BREAST', 'الثدي'), ('ENDOCRINE', 'الرأس والرقبة والغدد الصماء'), ('GI', 'أورام الجهاز الهضمي والكبد والبنكرياس'), ('SKIN_SOFT', 'الجلد والأنسجة الرخوة'), ('ABDOMEN', 'جراحة عامة: المرارة والزائدة والبطن'), ('HERNIA', 'الفتق وجدار البطن والصفن'), ('ANORECTAL', 'الشرج والمستقيم'), ('VASCULAR', 'الأوعية الدموية والقدم السكري'), ('EMERGENCY', 'الطوارئ والإصابات'), ('OTHER', 'أخرى')], default='OTHER', max_length=20, verbose_name='المجموعة'),
        ),
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
