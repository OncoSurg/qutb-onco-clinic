"""Starting drug list (common after oncology surgery, and adjuvant hormonal therapy) and exam
templates. Doses are adult suggestions only; the doctor edits them on every prescription.
Everything can be changed from the admin."""
from django.db import migrations

# trade name, generic, form, strength, suggested dose, suggested duration
DRUGS = [
    ("Augmentin", "Amoxicillin + Clavulanic acid", "أقراص", "1 g", "قرص كل 12 ساعة", "5–7 أيام"),
    ("Curam", "Amoxicillin + Clavulanic acid", "أقراص", "1 g", "قرص كل 12 ساعة", "5–7 أيام"),
    ("Flagyl", "Metronidazole", "أقراص", "500 mg", "قرص كل 8 ساعات", "5–7 أيام"),
    ("Ciprofar", "Ciprofloxacin", "أقراص", "500 mg", "قرص كل 12 ساعة", "5–7 أيام"),
    ("Cataflam", "Diclofenac potassium", "أقراص", "50 mg", "قرص كل 12 ساعة بعد الأكل", "5 أيام"),
    ("Brufen", "Ibuprofen", "أقراص", "400 mg", "قرص كل 8 ساعات بعد الأكل", "5 أيام"),
    ("Ketolac", "Ketorolac", "أقراص", "10 mg", "قرص كل 8 ساعات بعد الأكل", "بحد أقصى 5 أيام"),
    ("Panadol", "Paracetamol", "أقراص", "500 mg", "قرص إلى قرصين كل 8 ساعات عند اللزوم", "5 أيام"),
    ("Tramal", "Tramadol", "كبسولات", "50 mg", "كبسولة كل 8 ساعات عند اللزوم", "3–5 أيام"),
    ("Nexium", "Esomeprazole", "أقراص", "40 mg", "قرص يوميًا قبل الإفطار", "14 يومًا"),
    ("Controloc", "Pantoprazole", "أقراص", "40 mg", "قرص يوميًا قبل الإفطار", "14 يومًا"),
    ("Antodine", "Famotidine", "أقراص", "40 mg", "قرص يوميًا قبل النوم", "14 يومًا"),
    ("Motilium", "Domperidone", "أقراص", "10 mg", "قرص 3 مرات يوميًا قبل الأكل", "5 أيام"),
    ("Primperan", "Metoclopramide", "أقراص", "10 mg", "قرص 3 مرات يوميًا قبل الأكل", "5 أيام"),
    ("Clexane", "Enoxaparin", "حقن تحت الجلد", "40 mg", "حقنة تحت الجلد يوميًا", "حسب تعليمات الطبيب"),
    ("Fucidin", "Fusidic acid", "كريم", "2%", "دهان على الجرح مرتين يوميًا", "7 أيام"),
    ("Mebo", "", "مرهم", "", "دهان على الجرح مرتين يوميًا", "7 أيام"),
    ("Betadine", "Povidone-iodine", "محلول", "10%", "للغيار على الجرح", "حتى الالتئام"),
    ("Daflon", "Diosmin + Hesperidin", "أقراص", "500 mg", "قرص مرتين يوميًا", "شهر"),
    ("Duphalac", "Lactulose", "شراب", "", "15–30 مل يوميًا", "حسب الحاجة"),
    ("Nolvadex", "Tamoxifen", "أقراص", "20 mg", "قرص يوميًا", "حسب خطة العلاج"),
    ("Femara", "Letrozole", "أقراص", "2.5 mg", "قرص يوميًا", "حسب خطة العلاج"),
    ("Arimidex", "Anastrozole", "أقراص", "1 mg", "قرص يوميًا", "حسب خطة العلاج"),
    ("Aromasin", "Exemestane", "أقراص", "25 mg", "قرص يوميًا بعد الأكل", "حسب خطة العلاج"),
    ("Eltroxin", "Levothyroxine", "أقراص", "100 mcg", "قرص يوميًا على معدة فارغة (الجرعة حسب TSH)", "مستمر"),
    ("One-Alpha", "Alfacalcidol", "كبسولات", "0.25 mcg", "كبسولة يوميًا (حسب مستوى الكالسيوم)", "حسب تعليمات الطبيب"),
    ("Osteocare", "Calcium + Vitamin D", "أقراص", "", "قرص مرتين يوميًا", "شهر"),
]

TEMPLATES = [
    ("كشف الثدي", "BREAST", 10,
     "الشكوى: كتلة بالثدي (الجهة: … / المدة: …)\nألم: …\nإفرازات من الحلمة: …\nتغيّرات بالجلد أو الحلمة: …\n"
     "الدورة الشهرية / انقطاع الطمث: …\nالحمل والرضاعة: …\nأدوية هرمونية: …\nتاريخ عائلي لسرطان الثدي أو المبيض: …",
     "الثدي الأيمن: …\nالثدي الأيسر: …\nالكتلة: الموقع (الربع): … / الحجم: … سم / القوام: … / الحركة: … / "
     "الالتصاق بالجلد أو العضلة: …\nالجلد (peau d'orange / تقرّح): …\nالحلمة (انسحاب / إفراز): …\n"
     "الغدد الإبطية: …\nالغدد فوق الترقوة: …"),
    ("كشف الغدة الدرقية", "ENDOCRINE", 20,
     "الشكوى: تورّم بالرقبة منذ …\nتغيّر في الصوت: …\nصعوبة بلع / تنفس: …\nأعراض زيادة أو نقص إفراز الغدة: …\n"
     "تعرّض سابق لإشعاع على الرقبة: …\nتاريخ عائلي لأورام الغدة: …",
     "الغدة: الحجم: … / العقد: العدد … الحجم … القوام … / الحركة مع البلع: …\nالغدد العنقية: …\n"
     "القصبة الهوائية (منحرفة؟): …\nالأحبال الصوتية (منظار حنجرة): …"),
    ("كشف القولون والمستقيم", "GI", 30,
     "تغيّر عادة الإخراج: …\nنزيف شرجي: …\nألم بالبطن: …\nنقص وزن: … كجم خلال …\nأنيميا: …\n"
     "منظار سابق: …\nتاريخ عائلي لأورام القولون: …",
     "الحالة العامة (شحوب / هزال): …\nالبطن: كتلة: … / استسقاء: … / تضخم الكبد: …\n"
     "فحص شرجي إصبعي: المسافة من فتحة الشرج … سم / الحجم … / الحركة … / الدم على الإصبع: …\nالغدد الإربية: …"),
    ("كشف المعدة", "GI", 40,
     "عسر هضم / ألم فوق السرة: …\nقيء: …\nصعوبة بلع: …\nنقص وزن: …\nنزيف (قيء دم / براز أسود): …\nمنظار سابق: …",
     "الحالة العامة: …\nالبطن: كتلة: … / استسقاء: …\nالغدة فوق الترقوة اليسرى (Virchow): …\nفحص شرجي: …"),
    ("كشف الأنسجة الرخوة والجلد", "SKIN_SOFT", 50,
     "الشكوى: كتلة منذ …\nمعدل النمو: …\nألم: …\nتغيّر في لون أو شكل الجلد: …\nجراحة سابقة بنفس المكان: …",
     "الموقع: …\nالحجم: … سم\nالعمق (سطحي / عميق للّفافة): …\nالقوام: …\nالحركة: …\nالجلد فوق الكتلة: …\n"
     "الغدد الإقليمية: …"),
    ("متابعة بعد العملية", "OTHER", 60,
     "الأيام بعد العملية: …\nالشكوى الحالية: …\nألم: …\nحرارة: …\nإفرازات من الجرح: …",
     "الجرح: ملتئم / احمرار / إفراز / تجمّع سوائل: …\nالدرنقة: الكمية … مل / اللون …\nالغرز: …\n"
     "الحالة العامة: …"),
    ("متابعة دورية بعد علاج الورم", "OTHER", 70,
     "أعراض جديدة: …\nالوزن: …\nألم بالعظام: …\nسعال / ضيق تنفس: …\nالعلاج الحالي (هرموني / غيره): …",
     "موضع الورم الأصلي والندبة: …\nالغدد الليمفاوية: …\nالبطن والكبد: …\nعلامات ارتجاع: …"),
]


def seed(apps, schema_editor):
    Drug = apps.get_model("clinical", "Drug")
    ExamTemplate = apps.get_model("clinical", "ExamTemplate")
    for trade, generic, form, strength, dose, duration in DRUGS:
        Drug.objects.get_or_create(trade_name=trade, strength=strength, defaults={
            "generic_name": generic, "form": form, "default_dose": dose, "default_duration": duration,
        })
    for name, category, order, history, findings in TEMPLATES:
        ExamTemplate.objects.get_or_create(name=name, defaults={
            "category": category, "sort_order": order, "history_text": history, "findings_text": findings,
        })


class Migration(migrations.Migration):

    dependencies = [
        ("clinical", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
