"""Merging two files of the same patient (a duplicate opened by mistake, e.g. by an import).

Everything attached to the duplicate (visits, exams, surgeries, invoices, attachments,
prescriptions, tumor boards...) moves to the kept file, empty fields of the kept file are filled
from the duplicate, differing free-text history is kept under a note, then the duplicate is deleted.
"""
from collections import defaultdict

from django.db import transaction

from .matching import SUGGEST, name_words, phone_key, score
from .models import Patient

# filled on the kept file when empty there
FILL_FIELDS = ["phone", "national_id", "birth_date", "gender", "email", "area", "referring_doctor", "address",
               "tumor_type", "tumor_stage", "tumor_location", "treating_oncologist", "treating_center",
               "tnm_basis", "tnm_t", "tnm_n", "tnm_m", "histology", "grade", "er_status", "pr_status",
               "her2_status", "ki67", "pathology_ref"]
# free text: both kept when they differ
TEXT_FIELDS = ["present_history", "chronic_diseases", "allergies", "current_medications",
               "family_cancer_history", "chemotherapy_given", "radiotherapy_given"]


def related_counts(patient):
    """{label: count} of what is attached to a file (shown before merging)."""
    counts = {}
    for rel in Patient._meta.related_objects:
        if rel.one_to_many:
            n = rel.related_model.objects.filter(**{rel.field.name: patient}).count()
            if n:
                counts[str(rel.related_model._meta.verbose_name_plural)] = n
    return counts


def merge_patients(duplicate, kept):
    """Move everything from `duplicate` into `kept` and delete the duplicate. Returns the moved counts."""
    if duplicate.pk == kept.pk:
        raise ValueError("same file")
    moved = related_counts(duplicate)
    with transaction.atomic():
        for rel in Patient._meta.related_objects:
            if rel.one_to_many:
                rel.related_model.objects.filter(**{rel.field.name: duplicate}).update(**{rel.field.name: kept})
        national_id = duplicate.national_id
        if national_id and not kept.national_id:
            duplicate.national_id = None  # unique: free it before the kept file takes it
            duplicate.save(update_fields=["national_id"])
        for name in FILL_FIELDS:
            value = national_id if name == "national_id" else getattr(duplicate, name)
            if value not in (None, "") and getattr(kept, name) in (None, ""):
                setattr(kept, name, value)
        for name in TEXT_FIELDS:
            mine, theirs = getattr(kept, name).strip(), getattr(duplicate, name).strip()
            if theirs and theirs not in mine:
                setattr(kept, name, f"{mine}\n— من الملف المدموج {duplicate.file_number}: {theirs}" if mine else theirs)
        kept.registered_on = min(kept.registered_on, duplicate.registered_on)
        kept.is_general_surgery = kept.is_general_surgery or duplicate.is_general_surgery
        kept.save()
        duplicate.delete()
    return moved


def possible_duplicates(limit=200):
    """[(patient, other, score, reason)] pairs that may be the same person (same phone, or names that
    match after normalisation), best first. Names are compared within the same first name only."""
    patients = list(Patient.objects.only("id", "full_name", "phone", "file_number", "registered_on", "created_at"))
    by_first, by_phone = defaultdict(list), defaultdict(list)
    words = {}
    for p in patients:
        words[p.pk] = name_words(p.full_name)
        if words[p.pk]:
            by_first[words[p.pk][0]].append(p)
        key = phone_key(p.phone)
        if key:
            by_phone[key].append(p)
    pairs = {}
    for group in by_phone.values():
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                pairs[(a.pk, b.pk)] = (a, b, 90, "نفس التليفون")
    for group in by_first.values():
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                s = score(words[a.pk], words[b.pk])
                if s >= SUGGEST and s > pairs.get((a.pk, b.pk), (0, 0, 0))[2]:
                    pairs[(a.pk, b.pk)] = (a, b, s, {80: "نفس الاسم", 65: "نفس الاسم الأول والأخير"}.get(s, "اسم قريب"))
    result = []
    for a, b, s, why in pairs.values():
        older, newer = (a, b) if a.created_at <= b.created_at else (b, a)  # keep the older file
        result.append((older, newer, s, why))
    return sorted(result, key=lambda x: (-x[2], x[0].full_name))[:limit]
