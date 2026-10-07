"""Finding a patient who may already have a file, when a name is written differently
(أحمد / احمد، عبد الله / عبدالله، ة / ه، a triple vs a quadruple name, +20 / 0 phone...).

Used by the logbook import and by the merge page. Scores:
  100 same file number · 90 same phone · 80 same name after normalisation
   65 same first and last name · 50 the first name and at least one more word in common
Only 80+ is linked automatically; lower scores are offered as candidates for the user to confirm.
"""
import re

from .models import Patient, file_number_search

AUTO_LINK = 80
SUGGEST = 50
TITLES = {"ا", "اد", "د", "دكتور", "الحاج", "الحاجه", "حاج", "حاجه", "السيد", "السيده", "مدام", "استاذ", "م"}
ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def name_words(name):
    s = re.sub(r"[ً-ْٰـ]", "", (name or "").lower())   # diacritics, tatweel
    s = (s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ٱ", "ا")
         .replace("ة", "ه").replace("ى", "ي").replace("ؤ", "و").replace("ئ", "ي"))
    s = re.sub(r"[^\w\s]", " ", s)                       # «أ/»، «د.»، commas
    s = re.sub(r"\bعبد\s+ال", "عبدال", s)                 # عبد الله -> عبدالله
    s = re.sub(r"\bابو\s+", "ابو", s)                     # ابو بكر -> ابوبكر
    words = s.split()
    while words and words[0] in TITLES and len(words) > 1:  # «أ/» «الحاجة» before the name only:
        words.pop(0)                                         # «السيد» is also a family name
    return words


def phone_key(phone):
    digits = re.sub(r"\D", "", (phone or "").translate(ARABIC_DIGITS))
    if digits.startswith("0020"):
        digits = digits[4:]
    elif digits.startswith("20") and len(digits) == 12:
        digits = digits[2:]
    if len(digits) == 10 and digits.startswith("1"):
        digits = "0" + digits
    return digits if len(digits) >= 8 else ""


def score(words, other_words):
    if not words or not other_words:
        return 0
    if words == other_words:
        return 80
    if words[0] == other_words[0] and words[-1] == other_words[-1] and len(words) > 1 and len(other_words) > 1:
        return 65
    # one name shorter: the shorter is the start of the longer (محمد احمد علي / محمد احمد علي حسن)
    short, long_ = sorted((words, other_words), key=len)
    if len(short) >= 2 and long_[:len(short)] == short:
        return 65
    if words[0] == other_words[0] and len(set(words[1:]) & set(other_words[1:])) >= 1:
        return 50
    return 0


class Matcher:
    """Loads the patient list once; `find()` per name (the import checks many rows)."""

    def __init__(self, queryset=None):
        queryset = Patient.objects.all() if queryset is None else queryset
        self.patients = list(queryset.only("id", "full_name", "phone", "file_number", "birth_date", "registered_on"))
        self.words = {p.pk: name_words(p.full_name) for p in self.patients}
        self.phones = {}
        for p in self.patients:
            key = phone_key(p.phone)
            if key:
                self.phones.setdefault(key, []).append(p)

    def find(self, name="", phone="", file_number="", limit=4, exclude=None):
        """[(patient, score, reason)] best first."""
        found = {}

        def add(p, s, why):
            if exclude and p.pk == exclude:
                return
            if s > found.get(p.pk, (None, 0, ""))[1]:
                found[p.pk] = (p, s, why)

        digits = re.sub(r"\D", "", (file_number or "").translate(ARABIC_DIGITS))
        if digits:
            # the same file number exactly (the search also finds numbers *containing* it, and a
            # hospital ID can look like part of one of ours)
            for p in Patient.objects.filter(file_number_search(file_number)):
                if re.sub(r"\D", "", p.file_number) == digits:
                    add(p, 100, "نفس رقم الملف")
        key = phone_key(phone)
        for p in self.phones.get(key, []) if key else []:
            add(p, 90, "نفس التليفون")
        words = name_words(name)
        if words:
            for p in self.patients:
                s = score(words, self.words[p.pk])
                if s >= SUGGEST:
                    add(p, s, {80: "نفس الاسم", 65: "نفس الاسم الأول والأخير"}.get(s, "اسم قريب"))
        return sorted(found.values(), key=lambda x: (-x[1], x[0].full_name))[:limit]
