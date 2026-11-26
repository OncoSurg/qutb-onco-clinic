"""Uterus / ovary tumours and lymphoma get their own groups in the exam-sheet diagnosis list (the
general diagnoses reception can pick since 0019); soft tissue gets a general «tumour» entry.
Matching diagnoses that sat in «أخرى» (seeded or typed by the doctor) move to the new groups."""
from django.db import migrations

NEW = {
    "GYN": [
        "ورم بالرحم - Uterine tumor",
        "سرطان بطانة الرحم - Endometrial carcinoma",
        "ساركوما الرحم - Uterine sarcoma",
        "ورم ليفي بالرحم - Uterine fibroid",
        "سرطان عنق الرحم - Cervical cancer",
        "ورم بالمبيض - Ovarian tumor",
        "سرطان المبيض - Ovarian cancer",
        "كيس بالمبيض - Ovarian cyst",
    ],
    "LYMPH": [
        "ليمفوما - Lymphoma",
        "ليمفوما هودجكن - Hodgkin lymphoma",
        "ليمفوما لاهودجكن - Non-Hodgkin lymphoma",
        "تضخم الغدد الليمفاوية - Lymphadenopathy",
        "انتشار بالغدد الليمفاوية - Lymph node metastasis",
    ],
    "SKIN_SOFT": [
        "ورم بالأنسجة الرخوة - Soft tissue tumor",
    ],
}

# words that move an «أخرى» diagnosis to a new group (checked lower-case, English or Arabic)
MOVE = {
    "GYN": ["uter", "endometr", "cervi", "ovar", "رحم", "مبيض"],
    "LYMPH": ["lymphoma", "lymphadenopathy", "ليمفوما", "الغدد الليمفاوية"],
}


def forwards(apps, schema_editor):
    Diagnosis = apps.get_model("patients", "Diagnosis")
    for category, words in MOVE.items():
        for dx in Diagnosis.objects.filter(category="OTHER"):
            if any(word in dx.name.lower() for word in words):
                dx.category = category
                dx.save(update_fields=["category"])
    existing = list(Diagnosis.objects.values_list("name", flat=True))
    for category, names in NEW.items():
        for order, name in enumerate(names, start=10):
            arabic = name.split(" - ")[0].replace("ورم بال", "ورم ال")
            similar = [n for n in existing if n != name and (arabic in n or name.split(" - ")[0] in n)]
            if similar:  # already on file under a close spelling (seeded or typed by the doctor)
                continue
            dx, created = Diagnosis.objects.get_or_create(
                name=name, defaults={"category": category, "sort_order": order})
            if not created and dx.category == "OTHER":
                dx.category = category
                dx.save(update_fields=["category"])


def backwards(apps, schema_editor):
    Diagnosis = apps.get_model("patients", "Diagnosis")
    Diagnosis.objects.filter(category__in=["GYN", "LYMPH"]).update(category="OTHER")


class Migration(migrations.Migration):
    dependencies = [("patients", "0020_gyn_lymph_groups")]
    operations = [migrations.RunPython(forwards, backwards)]
