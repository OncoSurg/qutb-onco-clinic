"""Dropdown suggestions for the free-text history boxes, learned from what the doctors type.

Each saved box is split into short phrases (by line, comma, «،», «؛», «.»). A phrase newly added to
a patient's box counts one use; the list shows the starting phrases plus any typed phrase used for
at least LEARN_AFTER patients, most used first. The admin can hide or edit phrases
(الإدارة ← قوائم التاريخ المرضي).
"""
import re

from django.db.models import F, Q

from .models import HistoryPhrase

LEARN_AFTER = 2         # a typed phrase joins the list once added for this many patients
MAX_SUGGESTIONS = 60
MIN_LEN, MAX_LEN = 3, 60  # longer pieces are sentences, not reusable phrases
SPLIT = re.compile(r"[\n\r،,؛;.]+")


def fragments(text):
    """The distinct short phrases in a box ("سكر، ضغط\n- ربو" -> {"سكر", "ضغط", "ربو"})."""
    found = set()
    for part in SPLIT.split(text or ""):
        part = re.sub(r"\s+", " ", part).strip(" -–•*:")
        if MIN_LEN <= len(part) <= MAX_LEN:
            found.add(part)
    return found


# groups whose phrases also fit (colon cancer: anorectal complaints too, etc.); the sheet orders
# the list: the chosen group, then these, then phrases for any diagnosis, then the rest
RELATED_CATEGORIES = {
    "BREAST": ["SKIN_SOFT"], "ENDOCRINE": [], "GI": ["ANORECTAL", "ABDOMEN"],
    "SKIN_SOFT": ["BREAST", "VASCULAR"], "ABDOMEN": ["GI", "HERNIA"], "HERNIA": ["ABDOMEN"],
    "ANORECTAL": ["GI"], "VASCULAR": ["SKIN_SOFT"], "EMERGENCY": ["ABDOMEN"], "OTHER": [],
    "GYN": ["ABDOMEN"], "LYMPH": ["ENDOCRINE", "SKIN_SOFT"],
}


# boxes whose phrases carry a diagnosis group
GROUPED_FIELDS = {"present_history", "findings", "requested_tests"}  # = GROUPED in static/patients/phrase_picker.js


def learn(field, old_text, new_text, category=""):
    """Count the phrases added to one patient's box (re-saving the same text counts nothing); a
    new complaint phrase joins the group of the patient's diagnosis."""
    added = fragments(new_text) - fragments(old_text)
    for text in added:
        phrase, created = HistoryPhrase.objects.get_or_create(
            field=field, text=text,
            defaults={"uses": 1, "category": category if field in GROUPED_FIELDS else ""})
        if not created:
            HistoryPhrase.objects.filter(pk=phrase.pk).update(uses=F("uses") + 1)


def _listed(field):
    return (HistoryPhrase.objects.filter(field=field, is_hidden=False)
            .filter(Q(is_seed=True) | Q(uses__gte=LEARN_AFTER)).order_by("-uses", "text"))


def suggestions(field):
    """The dropdown list for a box: most used first."""
    return list(_listed(field).values_list("text", flat=True)[:MAX_SUGGESTIONS])


def suggestions_with_groups(field):
    """[[text, group code or ""], ...] most used first, for the sheet's search box."""
    return [list(row) for row in _listed(field).values_list("text", "category")[:MAX_SUGGESTIONS * 2]]
