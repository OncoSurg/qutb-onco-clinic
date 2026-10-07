"""Import surgeries from a logbook file (Excel .xlsx or CSV exported from a phone app).

1. read_table(): the sheet's header row + data rows, as text (dates as ISO text).
2. guess_mapping(): which column holds which field, from Arabic / English header words.
3. build_preview(): every row checked: date, patient (existing by file number / phone / exact name,
   or a new file), surgery type (existing or new), duplicate of a surgery already on file.
4. apply(): creates the chosen rows (patients, surgery types, surgeries) in one transaction.
"""
import csv
import io
import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

from django.db import transaction
from django.utils import timezone

MAX_ROWS = 2000
MAX_MB = 5

# target field -> (label, header words that point at it)
FIELDS = {
    "date": ("تاريخ العملية *", ["date", "تاريخ", "يوم", "day"]),
    "procedure": ("اسم العملية *", ["procedure", "operation", "surgery", "عملية", "العملية", "اجراء", "إجراء"]),
    "patient": ("اسم المريض *", ["patient name", "full name", "اسم المريض", "name", "اسم", "patient", "المريض"]),
    "phone": ("تليفون المريض", ["phone", "mobile", "tel", "تليفون", "موبايل", "هاتف", "جوال"]),
    "file_number": ("رقم الملف", ["file number", "file no", "mrn", "patient id", "record", "رقم الملف", "ملف",
                                   "id", "رقم"]),
    "diagnosis": ("التشخيص", ["diagnosis", "dx", "تشخيص", "التشخيص"]),
    "hospital": ("المستشفى", ["hospital", "location", "center", "مستشفى", "المستشفى", "مكان"]),
    "anesthesia": ("نوع التخدير", ["anesthesia", "anaesthesia", "تخدير"]),
    "duration": ("المدة (دقائق)", ["duration", "minutes", "time taken", "مدة", "المدة", "دقائق"]),
    "assistant": ("المساعد / الدور", ["assistant", "role", "supervisor", "مساعد", "الدور"]),
    "complications": ("المضاعفات", ["complication", "مضاعفات"]),
    "notes": ("ملاحظات", ["note", "comment", "remarks", "ملاحظات", "تعليق"]),
}
REQUIRED = ("date", "procedure", "patient")

ANESTHESIA = [  # (words, Surgery.AnesthesiaType value)
    (["local", "موضعي", "lignocaine", "lidocaine"], "LOCAL"),
    (["spinal", "epidural", "regional", "block", "نصفي", "إقليمي", "اقليمي", "شوكي"], "REGIONAL"),
    (["general", "عام", "كلي", "كامل"], "GENERAL"),
]

DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y/%m/%d", "%d/%m/%y", "%d-%m-%y",
                "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y"]
ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


class FileProblem(ValueError):
    """A file that cannot be read (shown to the user as is)."""


def _text(value):
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat(sep=" ", timespec="minutes")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def read_table(upload):
    """(headers, rows) from an .xlsx or .csv upload; rows are lists of text, empty rows dropped."""
    name = Path(upload.name).suffix.lower()
    if upload.size > MAX_MB * 1024 * 1024:
        raise FileProblem(f"الملف أكبر من {MAX_MB} ميجا.")
    if name in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        try:
            sheet = load_workbook(upload, read_only=True, data_only=True).active
            table = [[_text(v) for v in row] for row in sheet.iter_rows(values_only=True)]
        except Exception:
            raise FileProblem("مقدرتش أقرا ملف الـ Excel. افتحه واحفظه تاني بصيغة .xlsx وجرّب.")
    elif name == ".csv":
        raw = upload.read()
        for encoding in ("utf-8-sig", "cp1256"):  # phone exports are UTF-8; Excel on Arabic Windows is cp1256
            try:
                text = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise FileProblem("ترميز ملف الـ CSV مش مفهوم. احفظه بصيغة UTF-8 وجرّب.")
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t") if text.strip() else csv.excel
        table = [[c.strip() for c in row] for row in csv.reader(io.StringIO(text), dialect)]
    elif name == ".xls":
        raise FileProblem("الصيغة القديمة .xls مش مدعومة: افتح الملف في Excel واحفظه .xlsx أو .csv.")
    else:
        raise FileProblem("اختار ملف Excel (.xlsx) أو CSV.")

    table = [row for row in table if any(cell for cell in row)]
    if len(table) < 2:
        raise FileProblem("الملف فاضي أو فيه صف العناوين بس.")
    headers = [h or f"عمود {i + 1}" for i, h in enumerate(table[0])]
    width = len(headers)
    rows = [(row + [""] * width)[:width] for row in table[1:]]
    if len(rows) > MAX_ROWS:
        raise FileProblem(f"الملف فيه {len(rows)} صف: الحد الأقصى {MAX_ROWS} في المرة الواحدة. قسّمه على أكتر من ملف.")
    return headers, rows


def _norm(s):
    return re.sub(r"\s+", " ", (s or "").lower().replace("أ", "ا").replace("إ", "ا").replace("ة", "ه")).strip()


def _header_has(header, word):
    """Short words («id», «رقم») must be a whole word of the header; longer ones may be inside it."""
    header = _norm(header)
    if len(word) > 3:
        return word in header
    tokens = header.split()
    return word in tokens or word in [t[2:] for t in tokens if t.startswith("ال")]  # «الاسم» has «اسم»


def guess_mapping(headers):
    """{field: column index or None}. Each field tries its words in priority order (so «Patient ID»
    goes to the file number and «Patient Name» to the name); specific fields pick first."""
    mapping, used = {}, set()
    for field in ["file_number", "phone", "date", "procedure", "diagnosis", "hospital", "anesthesia",
                  "duration", "assistant", "complications", "notes", "patient"]:
        mapping[field] = None
        for word in (_norm(w) for w in FIELDS[field][1]):
            found = next((i for i, h in enumerate(headers) if i not in used and _header_has(h, word)), None)
            if found is not None:
                mapping[field] = found
                used.add(found)
                break
    return mapping


SHORT_DATE = re.compile(r"(\d{1,2})[/.\-](\d{1,2})[/.\-]\d{2,4}")
DATE_ORDERS = [("dmy", "يوم / شهر / سنة (31/12/2025)"), ("mdy", "شهر / يوم / سنة (12/31/2025)")]


def detect_date_order(values):
    """«dmy» or «mdy» for a column of dates: a first number above 12 can only be a day, a second
    above 12 only a day too; when nothing tells (all ≤ 12) day first, as written in Egypt."""
    firsts, seconds = [], []
    for v in values:
        m = SHORT_DATE.match((v or "").translate(ARABIC_DIGITS).strip())
        if m:
            firsts.append(int(m.group(1)))
            seconds.append(int(m.group(2)))
    if any(n > 12 for n in seconds) and not any(n > 12 for n in firsts):
        return "mdy"
    return "dmy"


def parse_date(text, order="dmy"):
    """A surgery date from the usual phone / Excel spellings, short dates read in `order`."""
    text = (text or "").translate(ARABIC_DIGITS).strip()
    if not text:
        return None
    if re.fullmatch(r"\d{5}(\.\d+)?", text):  # an Excel serial number kept as text
        return datetime(1899, 12, 30) + timedelta(days=float(text))
    formats = DATE_FORMATS if order == "dmy" else [
        f.replace("%d/%m", "%m/%d").replace("%d-%m", "%m-%d").replace("%d.%m", "%m.%d") for f in DATE_FORMATS]
    first = "%d/%m/%Y %H:%M" if order == "dmy" else "%m/%d/%Y %H:%M"
    for candidate in (text, text.split(" ")[0], text.split("T")[0]):
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", first, *formats):
            try:
                return datetime.strptime(candidate, fmt)
            except ValueError:
                continue
    return None


def _anesthesia(text):
    t = _norm(text)
    for words, value in ANESTHESIA:
        if any(w in t for w in words):
            return value
    return "GENERAL"


def _cell(row, mapping, field):
    i = mapping.get(field)
    return row[i].strip() if i is not None and i < len(row) else ""


def build_preview(rows, mapping, choices=None, date_order="dmy"):
    """One dict per file row: values, the patient it goes to, surgery type, and why it is skipped.

    The patient: candidates from patients.matching (file number, phone, name written differently);
    a sure match (score 80+) or a probable one (same first and last name, 65) is preselected and the
    user can change it per row (`choices`: {line: "new" or patient pk}); otherwise a new file."""
    from patients.matching import AUTO_LINK, Matcher
    from patients.models import Patient
    from .models import Surgery, SurgeryType

    choices = choices or {}
    matcher = Matcher()
    types = {t.name.strip().lower(): t for t in SurgeryType.objects.all()}
    preview, seen = [], set()
    for n, row in enumerate(rows, start=2):  # row 1 = headers, as Excel numbers them
        r = {"line": n, **{f: _cell(row, mapping, f) for f in FIELDS}, "problem": "", "patient_obj": None}
        when = parse_date(r["date"], date_order)
        if not when:
            r["problem"] = "التاريخ مش مفهوم" if r["date"] else "مفيش تاريخ"
        elif not r["procedure"]:
            r["problem"] = "مفيش اسم عملية"
        elif not (r["patient"] or r["file_number"] or r["phone"]):
            r["problem"] = "مفيش اسم مريض"
        r["when"] = when
        r["candidates"] = matcher.find(r["patient"], r["phone"], r["file_number"])
        top = r["candidates"][0] if r["candidates"] else None
        choice = str(choices.get(n, ""))
        if choice == "new":
            patient = None
        elif choice.isdigit():
            patient = next((c[0] for c in r["candidates"] if c[0].pk == int(choice)), None) \
                or Patient.objects.filter(pk=int(choice)).first()
        else:
            patient = top[0] if top and top[1] >= 65 else None
        r["patient_obj"] = patient
        r["choice"] = str(patient.pk) if patient else "new"
        # a probable match chosen by the program (not a sure one): the user should look at it
        r["review"] = bool(patient and not choice and top and top[1] < AUTO_LINK)
        if patient and all(c[0].pk != patient.pk for c in r["candidates"]):
            r["candidates"].insert(0, (patient, 100, "اخترته"))
        r["type_obj"] = types.get(r["procedure"].strip().lower())
        if not r["problem"] and patient and r["type_obj"] and Surgery.objects.filter(
                patient=patient, surgery_type=r["type_obj"], date__date=when.date()).exists():
            r["problem"] = "متسجّلة قبل كده"
        key = (patient.pk if patient else (r["file_number"] or r["phone"] or r["patient"]),
               r["procedure"].lower(), when and when.date())
        if not r["problem"] and key in seen:
            r["problem"] = "مكررة في الملف"
        seen.add(key)
        preview.append(r)
    return preview


def apply(preview, chosen_lines, user, doctor, mark_done=False):
    """Create the chosen rows. Returns (surgeries created, new patients, new surgery types)."""
    from patients.models import Patient
    from .models import Surgery, SurgeryType

    from patients.matching import name_words, phone_key

    created = new_patients = new_types = 0
    today = timezone.localdate()
    opened = {}  # new patient key -> the file just opened (same person on several rows)
    with transaction.atomic():
        for r in preview:
            if r["line"] not in chosen_lines or r["problem"]:
                continue
            when = r["when"]
            if when.time() == time(0, 0):
                when = datetime.combine(when.date(), time(9, 0))
            when = timezone.make_aware(when) if timezone.is_naive(when) else when
            patient = r["patient_obj"]
            key = (" ".join(name_words(r["patient"])), phone_key(r["phone"]), r["file_number"])
            if patient is None and key in opened:
                patient = opened[key]
            if patient is None:
                patient = opened[key] = Patient.objects.create(
                    full_name=r["patient"] or f"مريض {r['file_number'] or r['phone']}", phone=r["phone"],
                    tumor_type=r["diagnosis"], registered_by=user,
                    registered_on=min(when.date(), today),  # the file opens with the surgery
                )
                r["patient_obj"] = patient
                new_patients += 1
            elif r["diagnosis"] and not patient.tumor_type:
                patient.tumor_type = r["diagnosis"]
                patient.save(update_fields=["tumor_type", "updated_at"])
            stype = r["type_obj"]
            if stype is None:
                stype, made = SurgeryType.objects.get_or_create(
                    name=r["procedure"].strip()[:200], defaults={"default_price": Decimal("0")})
                new_types += made
                r["type_obj"] = stype
            notes = "\n".join(x for x in (
                f"المساعد / الدور: {r['assistant']}" if r["assistant"] else "", r["notes"],
                "مستوردة من ملف logbook") if x)
            minutes = re.sub(r"\D", "", r["duration"].translate(ARABIC_DIGITS))
            past = when.date() < today
            Surgery.objects.create(
                patient=patient, surgery_type=stype, date=when, lead_surgeon=doctor,
                hospital=r["hospital"][:200], anesthesia_type=_anesthesia(r["anesthesia"]),
                duration_minutes=int(minutes) if minutes else 0,  # 0 = not recorded
                complications=r["complications"], post_op_notes=notes,
                outcome=("COMPLICATED" if r["complications"] else "SUCCESS") if (mark_done and past) else "",
            )
            created += 1
    return created, new_patients, new_types
