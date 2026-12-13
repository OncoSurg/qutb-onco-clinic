import re
from datetime import date, datetime, time, timedelta
from pathlib import Path

from django import forms
from django.utils import timezone
from django.utils.html import format_html, format_html_join

from oncoclinic_core.i18n import translate_form, tr
from oncoclinic_core.forms import EMPTY_LABEL, ArabicEmptyLabelMixin, DatalistInput, DiagnosisInput, distinct_values
from .phrases import learn
from .models import (AREA_TO_CATEGORY, ClinicalExam, ComplaintArea, Diagnosis, Patient, PatientAttachment, VisitType,
                     complaint_area_choices, resolve_complaint_area)

# Beni Suef districts first (the clinic's area), then the nearby governorates
BENI_SUEF_AREAS = [
    "بني سويف", "بني سويف الجديدة", "الواسطى", "ناصر", "إهناسيا", "ببا", "الفشن", "سمسطا",
    "الفيوم", "المنيا", "الجيزة", "القاهرة",
]

HISTOLOGY_SUGGESTIONS = [
    "Invasive ductal carcinoma (NST)", "Invasive lobular carcinoma", "Ductal carcinoma in situ (DCIS)",
    "Papillary thyroid carcinoma", "Follicular thyroid carcinoma", "Medullary thyroid carcinoma",
    "Adenocarcinoma", "Mucinous adenocarcinoma", "Signet ring cell carcinoma", "Squamous cell carcinoma",
    "Gastrointestinal stromal tumor (GIST)", "Liposarcoma", "Leiomyosarcoma", "Melanoma", "Lymphoma",
]

UPLOAD_EXTENSIONS = {"jpg", "jpeg", "png", "webp", "gif", "pdf", "doc", "docx"}
UPLOAD_MAX_MB = 25


def _text(rows=3):
    return forms.Textarea(attrs={"rows": rows})


HISTORY_FIELDS = ["chronic_diseases", "allergies", "current_medications", "family_cancer_history"]


class PhraseTextarea(forms.Textarea):
    """Free-text box with a dropdown of common phrases above it (patients.phrases): picking one
    writes it into the text where the cursor is (static patients/phrase_picker.js)."""

    def __init__(self, field_key, rows=3, attrs=None):
        super().__init__({"rows": rows, **(attrs or {})})
        self.field_key = field_key

    def render(self, name, value, attrs=None, renderer=None):
        from django.urls import reverse
        from django.utils.html import json_script
        from .phrases import suggestions_with_groups
        box = super().render(name, value, attrs, renderer)
        box_id = (attrs or {}).get("id") or f"id_{name}"
        # a search box over the list (most used first; the top ones also as one-tap buttons) and
        # «＋ إضافة» for a new phrase: static patients/phrase_picker.js
        pick = format_html(
            '<div class="phrase-search"><input type="search" class="phrase-pick" data-for="{}" data-field="{}" '
            'data-add-url="{}" autocomplete="off" aria-label="{}" placeholder="{}">{}</div>',
            box_id, self.field_key, reverse("patients:phrase-add"), tr("البحث في القائمة"),
            tr("＋ اختر من القائمة أو اكتب عبارة جديدة…"), json_script(suggestions_with_groups(self.field_key)))
        return format_html('<div class="phrase-box">{}{}</div>', pick, box)


# --- diagnosis dropdown -------------------------------------------------------------------

def diagnosis_groups():
    """The active diagnosis list as [(group label, [names...], general surgery?)], groups in Category
    order; the flag is True / False for groups that decide the case type, None for mixed groups."""
    def case_flag(code):
        if code in Diagnosis.GENERAL_SURGERY_CATEGORIES:
            return True
        return False if code in Diagnosis.ONCOLOGY_CATEGORIES else None

    groups = {c.label: ([], case_flag(c.value)) for c in Diagnosis.Category}
    for d in Diagnosis.objects.filter(is_active=True):  # ordered by category, sort_order, name
        groups[d.get_category_display()][0].append(d.name)
    codes = {c.label: c.value for c in Diagnosis.Category}
    return [(label, names, gs, codes[label]) for label, (names, gs) in groups.items() if names]


class DiagnosisChoiceMixin:
    """`tumor_type` becomes a searchable diagnosis list (DiagnosisInput); a diagnosis typed that
    is not in the list is kept as written and added to the list (group "أخرى") on save."""

    def setup_diagnosis(self):
        self.fields["tumor_type"] = forms.CharField(
            label="التشخيص", required=False, max_length=200,
            widget=DiagnosisInput(groups=diagnosis_groups()),
            help_text="اكتب أول حرفين أو ثلاثة واختر من القائمة · لو التشخيص مش موجود اكتبه كامل وهيتضاف للقائمة",
        )

    def remember_new_diagnosis(self):
        name = (self.cleaned_data.get("tumor_type") or "").strip()[:200]
        if name and not Diagnosis.objects.filter(name=name).exists():
            Diagnosis.objects.create(name=name, category=Diagnosis.Category.OTHER, sort_order=500)

# --- uploads (labs / radiology) ---------------------------------------------------------------

class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleFileInput(attrs={
            "accept": ",".join("." + e for e in sorted(UPLOAD_EXTENSIONS)),
        }))
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        files = data if isinstance(data, (list, tuple)) else ([data] if data else [])
        if not files:
            if self.required:
                raise forms.ValidationError(tr("اختر ملفًا واحدًا على الأقل."))
            return []
        cleaned = [super(MultipleFileField, self).clean(f, initial) for f in files]
        for f in cleaned:
            ext = Path(f.name).suffix.lower().lstrip(".")
            if ext not in UPLOAD_EXTENSIONS:
                raise forms.ValidationError(tr("الملف «{0}» غير مسموح. المسموح: صور، PDF، Word.").format(f.name))
            if f.size > UPLOAD_MAX_MB * 1024 * 1024:
                raise forms.ValidationError(tr("الملف «{0}» أكبر من {1} ميجا.").format(f.name, UPLOAD_MAX_MB))
        return cleaned


def save_uploads(patient, files, user, attachment_type, source, test_date=None, title=""):
    """One PatientAttachment per file; title defaults to the type and date."""
    label = PatientAttachment.AttachmentType(attachment_type).label
    many = len(files) > 1
    created = []
    for i, f in enumerate(files, start=1):
        if title:
            name = f"{title} ({i})" if many else title
        elif test_date:
            name = f"{label} {test_date:%Y-%m-%d}" + (f" ({i})" if many else "")
        else:
            name = f"{label} - {Path(f.name).stem}"
        created.append(PatientAttachment.objects.create(
            patient=patient, attachment_type=attachment_type, source=source, test_date=test_date,
            title=name[:200], file=f, uploaded_by=user,
        ))
    return created


class AttachmentUploadForm(ArabicEmptyLabelMixin, forms.Form):
    files = MultipleFileField(label="الملفات", help_text="صور أو PDF · يمكن اختيار أكثر من ملف · أو الصق صورة (Ctrl+V)")
    attachment_type = forms.ChoiceField(label="النوع", choices=PatientAttachment.AttachmentType.choices,
                                        initial=PatientAttachment.AttachmentType.LAB)
    source = forms.ChoiceField(label="المصدر", choices=PatientAttachment.Source.choices,
                               initial=PatientAttachment.Source.CLINIC)
    test_date = forms.DateField(label="تاريخ التحليل / الأشعة", required=False,
                                widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}))
    title = forms.CharField(label="العنوان", required=False, max_length=200,
                            help_text="اختياري، مثال: صورة دم كاملة، أشعة مقطعية على البطن")

    def save(self, patient, user):
        d = self.cleaned_data
        return save_uploads(patient, d["files"], user, d["attachment_type"], d["source"], d["test_date"], d["title"])


# --- patient registration / edit ----------------------------------------------------------------

# an appointment up to this far ahead (or earlier today) = the patient is here: checked in, fee due
ARRIVED_WITHIN = timedelta(minutes=15)

def add_visit_fields(form, with_fee, visit_type):
    """The visit's time, its fee (users who can bill) and the lab / imaging uploads: on the
    registration and on an old patient's new visit (VisitForm). Field ids match the fee script."""
    form.fields["visit_at"] = forms.DateTimeField(
        label="موعد الكشف", required=False,
        initial=timezone.localtime().replace(second=0, microsecond=0),
        widget=forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={
            "type": "datetime-local",
            # the page decides «here now» (fee fields) with the server's rule and clock
            "data-arrived-within": int(ARRIVED_WITHIN.total_seconds() // 60),
            "data-server-now": int(timezone.now().timestamp() * 1000),
        }),
        help_text="دلوقتي = المريض موجود (حضر) · ساعة أو يوم جاي = حجز موعد · تاريخ قديم = ملف قديم",
    )
    if with_fee:  # reception / admin: the fee goes to today's revenue (billing.visits)
        import json
        from billing.models import Invoice
        from billing.visits import visit_prices
        prices = visit_prices()
        form.fields["visit_fee"] = forms.DecimalField(
            label="قيمة الكشف (ج.م)", required=False, min_value=0, max_digits=10, decimal_places=2,
            initial=prices[visit_type],
            help_text="من أسعار العيادة · اكتب 0 لو مجاني · بيتحصّل لما المريض يكون موجود",
            widget=forms.NumberInput(attrs={"step": "1", "data-prices": json.dumps(
                {k: f"{v:.2f}" for k, v in prices.items()})}),
        )
        form.fields["fee_method"] = forms.ChoiceField(
            label="طريقة الدفع", choices=Invoice.PaymentMethod.choices, required=False,
            initial=Invoice.PaymentMethod.CASH)
        form.fields["fee_collected"] = forms.BooleanField(
            label="اتدفع دلوقتي", required=False, initial=True,
            help_text="لو مش متعلّمة: بتتسجّل فاتورة بمبلغ مستحق على المريض")
    form.fields["upload_files"] = MultipleFileField(
        label="ملفات التحاليل والأشعات", required=False,
        help_text="اختياري · صور أو PDF · يمكن اختيار أكثر من ملف",
    )
    form.fields["upload_type"] = forms.ChoiceField(
        label="النوع", choices=PatientAttachment.AttachmentType.choices, required=False,
        initial=PatientAttachment.AttachmentType.LAB,
    )
    form.fields["upload_source"] = forms.ChoiceField(
        label="المصدر", choices=PatientAttachment.Source.choices, required=False,
        initial=PatientAttachment.Source.CLINIC,
    )


MOBILE_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
MOBILE_ERROR = "رقم الموبايل لازم يكون 11 رقم ويبدأ بـ 010 أو 011 أو 012 أو 015 · لو المريض مالوش رقم سيب الخانة فاضية."


def clean_mobile(value):
    """An Egyptian mobile as 01XXXXXXXXX ('' when empty). Spaces, dashes, Arabic digits, +20 / 0020
    are accepted; anything else (01, 0000000000, a 10- or 13-digit number) is refused."""
    raw = (value or "").strip()
    if not raw:
        return ""
    digits = re.sub(r"\D", "", raw.translate(MOBILE_DIGITS))
    if digits.startswith("0020"):
        digits = digits[4:]
    elif digits.startswith("20") and len(digits) == 12:
        digits = digits[2:]
    if len(digits) == 10 and digits.startswith("1"):
        digits = "0" + digits
    if not re.fullmatch(r"01[0125]\d{8}", digits):
        raise forms.ValidationError(MOBILE_ERROR)
    return digits


def add_complaint_area_fields(form, name, new_name, current="", help_text=""):
    """«التشخيص العام» as a list (built-in + added types) and, for «أخرى», a box to write a new type
    (`new_name`), which `resolve_complaint_area` stores and lists from then on. The select carries
    `data-other` so the box shows only while «أخرى» is chosen (script in base.html)."""
    choices = complaint_area_choices()
    if current and current not in dict(choices):  # a type hidden since: keep the patient's own value
        choices.insert(-1, (current, dict(ComplaintArea.choices).get(current, current)))
    form.fields[name] = forms.ChoiceField(
        label="التشخيص العام", required=False, choices=[("", EMPTY_LABEL), *choices], help_text=help_text,
        widget=forms.Select(attrs={"data-other": f"id_{new_name}"}))
    form.fields[new_name] = forms.CharField(
        label="اكتب التشخيص العام", required=False, max_length=60,
        help_text="بيتضاف للقايمة ويظهر المرة الجاية")


class PatientForm(ArabicEmptyLabelMixin, forms.ModelForm):
    """Registration (reception and doctor) and edit: the visit, personal data and history. The
    diagnosis and oncology data are the doctor's, written once on the exam sheet (ExamSheetForm)."""
    # Form sections, in the order they appear on the register/edit screen
    SECTIONS = [
        # registration: visit type, appointment, general diagnosis, fee; edit: file date, general diagnosis
        ("الزيارة والموعد", ["first_visit", "visit_at", "registered_on", "complaint_area", "complaint_area_new",
                            "visit_fee", "fee_method", "fee_collected"]),
        ("البيانات الأساسية", ["full_name", "phone", "age", "gender", "national_id", "email",
                               "area", "village", "referring_doctor", "address"]),
        ("التحاليل والأشعات", ["upload_files", "upload_type", "upload_source"]),  # registration only
    ]

    class Meta:
        model = Patient
        fields = [
            "registered_on", "complaint_area", "full_name", "national_id", "gender", "phone", "email",
            "area", "village", "referring_doctor", "address",
        ]
        widgets = {
            "registered_on": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "address": _text(2),
        }

    # Age instead of a birth date: stored as 1 January of (file year - age), see save()
    age = forms.IntegerField(label="السن", required=False, min_value=0, max_value=120,
                             help_text="بالسنين وقت فتح الملف")

    def __init__(self, *args, with_uploads=False, with_fee=False, **kwargs):
        super().__init__(*args, **kwargs)
        p = self.instance
        if p.pk and p.birth_date:
            self.initial["age"] = p.age_at(p.registered_on)
        self.fields["registered_on"].required = False  # empty = today (clean_registered_on)
        self.fields["registered_on"].label = "تاريخ الكشف / فتح الملف"
        self.fields["registered_on"].help_text = (
            "النهارده افتراضيًا · لملف قديم اكتب تاريخه الحقيقي" if not p.pk
            else "رقم الملف مش بيتغيّر لو عدّلت التاريخ")
        self.fields["phone"].help_text = "موبايل 11 رقم (01…) · لتذكير المريض بالمواعيد على واتساب"
        self.fields["phone"].widget.attrs.update({"inputmode": "tel", "placeholder": "01xxxxxxxxx"})
        add_complaint_area_fields(self, "complaint_area", "complaint_area_new", p.complaint_area,
                                  "بشكل عام (الثدي، الشرج، القولون…) · التشخيص الدقيق بيكتبه الطبيب")
        # Suggestions keep spellings consistent so statistics can group them
        suggest = {"village": (), "referring_doctor": ()}
        for name, defaults in suggest.items():
            field = self.fields[name]
            field.widget = DatalistInput(
                options=distinct_values(Patient.objects.all(), name, defaults),
                attrs=field.widget.attrs,
            )
            field.widget.is_required = field.required
        # the district: the fixed list only (not every spelling typed before), so statistics group well
        self.fields["area"].widget = DatalistInput(options=BENI_SUEF_AREAS, attrs=self.fields["area"].widget.attrs)
        self.fields["area"].label = "المركز"
        self.fields["area"].help_text = "اختار المركز من القايمة · القرية أو الحي في الخانة اللي بعدها"
        self.fields["village"].help_text = "اختياري"

        if with_uploads:
            # registration: the file date follows the visit (an old paper file keeps its date); the
            # national ID, detailed address and email can be added later from «تعديل البيانات»
            for name in ("registered_on", "national_id", "address", "email"):
                self.fields.pop(name)
            self.fields["first_visit"] = forms.ChoiceField(
                label="نوع الزيارة", required=False, initial=VisitType.EXAM,
                choices=[*VisitType.choices, ("", "بدون زيارة (تسجيل بيانات فقط)")],
            )
            add_visit_fields(self, with_fee, VisitType.EXAM)
            # an old patient registered again by mistake: show the files with that name / phone
            self.fields["new_patient_confirm"] = forms.BooleanField(
                label="ده مريض جديد فعلاً (مش صاحب ملف من اللي فوق)", required=False)
            self.matches = []
        translate_form(self)  # fields added above, for English users

    def clean_upload_type(self):
        return self.cleaned_data["upload_type"] or PatientAttachment.AttachmentType.LAB

    def clean_upload_source(self):
        return self.cleaned_data["upload_source"] or PatientAttachment.Source.CLINIC

    def clean_national_id(self):
        national_id = (self.cleaned_data["national_id"] or "").strip()
        if not national_id:
            return None  # unknown: NULL, so many patients can have none
        duplicate = Patient.objects.filter(national_id=national_id).exclude(pk=self.instance.pk).first()
        if duplicate:
            raise forms.ValidationError(
                tr("الرقم القومي مسجل بالفعل للمريض {0} (رقم الملف {1}).").format(duplicate.full_name, duplicate.file_number)
            )
        return national_id

    def clean_registered_on(self):
        day = self.cleaned_data["registered_on"] or timezone.localdate()
        if day > timezone.localdate():
            raise forms.ValidationError("تاريخ الكشف ماينفعش يكون بعد النهارده.")
        return day

    def clean_phone(self):
        return clean_mobile(self.cleaned_data.get("phone"))

    def clean_visit_at(self):
        return self.cleaned_data.get("visit_at") or timezone.now()

    def clean(self):
        cleaned = super().clean()
        if "new_patient_confirm" in self.fields and not cleaned.get("new_patient_confirm"):
            from .matching import Matcher
            name = cleaned.get("full_name") or ""
            self.matches = [p for p, s, why in Matcher().find(name, cleaned.get("phone") or "", limit=5)]
            if self.matches:
                self.add_error(None, tr("فيه ملف قديم بنفس الاسم أو التليفون: لو هو نفس المريض افتح ملفه وسجّل "
                                        "له زيارة جديدة (كشف أو إعادة) · لو مريض تاني علّم «ده مريض جديد فعلاً»."))
        if not self.errors:  # «أخرى» + a written type: listed from now on (only once the form is saved)
            cleaned["complaint_area"] = resolve_complaint_area(cleaned.get("complaint_area"),
                                                               cleaned.get("complaint_area_new"))
        return cleaned

    def save(self, commit=True):
        p = self.instance
        if "visit_at" in self.fields and not p.pk:
            # the file opens with the visit: an old visit dates the file, a future booking opens it today
            p.registered_on = min(timezone.localtime(self.cleaned_data["visit_at"]).date(), timezone.localdate())
        age = self.cleaned_data.get("age")
        if age is None:
            p.birth_date = None
        elif not p.birth_date or p.age_at(p.registered_on) != age:
            # only when the age was changed: an exact birth date already on file is kept
            p.birth_date = date(p.registered_on.year - age, 1, 1)
        return super().save(commit=commit)

    def sections(self):
        return [
            (title, [self[name] for name in names if name in self.fields])
            for title, names in self.SECTIONS
            if any(name in self.fields for name in names)
        ]


class VisitForm(ArabicEmptyLabelMixin, forms.Form):
    """An old patient comes again: a new visit in the same file (same number and first-visit date),
    كشف جديد or إعادة, with its fee and the new labs / imaging."""
    SECTIONS = [
        ("الزيارة", ["first_visit", "visit_at", "visit_fee", "fee_method", "fee_collected"]),
        ("التحاليل والأشعات الجديدة", ["upload_files", "upload_type", "upload_source"]),
    ]
    first_visit = forms.ChoiceField(label="نوع الزيارة", choices=VisitType.choices,
                                    initial=VisitType.REVISIT)

    def __init__(self, *args, with_fee=False, **kwargs):
        super().__init__(*args, **kwargs)
        add_visit_fields(self, with_fee, VisitType.REVISIT)
        self.fields["visit_at"].label = "موعد الزيارة"
        self.fields["visit_at"].help_text = "دلوقتي = المريض موجود (حضر) · ساعة أو يوم جاي = حجز موعد · تاريخ قديم = زيارة قديمة"
        translate_form(self)

    clean_upload_type = PatientForm.clean_upload_type
    clean_upload_source = PatientForm.clean_upload_source
    clean_visit_at = PatientForm.clean_visit_at
    sections = PatientForm.sections


# --- doctor's exam sheet -------------------------------------------------------------------

# Patient fields the doctor fills on the exam sheet (not on the reception's registration form)
SHEET_PATIENT_FIELDS = ["tumor_side", "tumor_location", "current_status", "treating_oncologist", "treating_center",
                        "chemotherapy_given", "radiotherapy_given"]

ONCOLOGY_FIELDS = ["tnm_basis", "tnm_t", "tnm_n", "tnm_m", "histology", "grade",
                   "er_status", "pr_status", "her2_status", "ki67", "pathology_ref"]


def append_dated(history, text, day):
    """Add new symptoms to the history as a dated line (nothing added when the text is empty)."""
    text = (text or "").strip()
    if not text:
        return history
    history = (history or "").rstrip()
    return history + ("\n" if history else "") + f"{day:%Y-%m-%d}: {text}"


def result_lines(requested_tests):
    """One 'test: ' line per requested test, ready to be filled with the results."""
    names = [t.strip() for t in re.split(r"[\n\r،,؛;]+", requested_tests or "")]
    return "\n".join(f"{t}: " for t in names if t)


POSTOP_PREFIX = "ما بعد "  # a post-op visit's exam starts with «ما بعد <operation>»
POSTOP_NOTES_LABEL = "ملاحظات (لو فيه)"


def _without_postop(text):
    """Findings without the «ما بعد <operation>» line (it is not a phrase to learn)."""
    return "\n".join(line for line in (text or "").split("\n") if not line.startswith(POSTOP_PREFIX))


class ExamSheetForm(DiagnosisChoiceMixin, ArabicEmptyLabelMixin, forms.Form):
    """The doctor's one page and the visit record: 1) history (kept on the patient) 2) the clinical
    exam (a new dated entry, linked to that day's visit, which is marked done), diagnosis, stage,
    oncology data and treatment 3) surgical decision, requested tests and the next visit (booked)."""
    present_history = forms.CharField(
        label="التاريخ المرضي", required=False, widget=PhraseTextarea("present_history", rows=2),
        help_text="الشكوى وتطور المرض · يُحفظ في ملف المريض ويمكن تعديله في كل كشف",
    )
    findings = forms.CharField(
        label="الفحص السريري", required=False, widget=PhraseTextarea("findings", rows=2),
        help_text="يُحفظ ككشف جديد بتاريخ الكشف اللي فوق واسمك · الكشوفات السابقة تظهر تحت",
    )
    # «متابعة عملية»: the exam is «ما بعد <operation>» + notes, not improved / same / worse
    postop_surgery = forms.CharField(label="متابعة بعد عملية", required=False, max_length=200,
                                     help_text="نوع العملية: اختار من القايمة أو اكتبها",
                                     widget=forms.TextInput(attrs={"placeholder": "مثال: استئصال جذري للثدي"}))
    new_symptoms = forms.CharField(label="أعراض جديدة", required=False, widget=_text(2),
                                   help_text="بتتضاف للتاريخ المرضي بتاريخ الكشف")
    tumor_stage = forms.CharField(label="المرحلة (Stage)", required=False, max_length=50)
    is_general_surgery = forms.BooleanField(label="حالة جراحة عامة", required=False, help_text="علّمها لحالات الجراحة العامة: بيتشال TNM والكيماوي والإشعاعي والـ MDT · بتتعلّم لوحدها لما تختار تشخيص جراحة عامة")
    examined_on = forms.DateField(label="تاريخ الكشف", required=False,
                                  widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
                                  help_text="النهارده افتراضيًا · لكشف قديم اكتب تاريخه")
    visit_type = forms.ChoiceField(label="كشف / إعادة", choices=VisitType.choices, required=False)
    # Surgical decision: saved with this exam; the latest one is the patient's current decision
    surgical_decision = forms.ChoiceField(
        label="القرار الجراحي", required=False,
        choices=[("", "— لم يُحدَّد —"), *ClinicalExam.SurgicalDecision.choices],
    )
    planned_procedure = forms.CharField(label="العملية المقترحة", required=False, max_length=200,
                                        help_text="اختر من قائمة العمليات أو اكتبها")
    decision_notes = forms.CharField(label="تفاصيل القرار", required=False, widget=_text(2),
                                     help_text="مثال: بعد أشعة مقطعية على الصدر · ميعاد العملية المبدئي")
    # Tumor Board (MDT) result: recorded here with the decision (one place for the treatment plan)
    tb_meeting_date = forms.DateField(label="تاريخ اجتماع Tumor Board", required=False,
                                      widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}))
    tb_plan = forms.ChoiceField(label="خطة Tumor Board", required=False)
    tb_decision = forms.CharField(label="قرار Tumor Board والتوصيات", required=False, widget=_text(2))
    tb_attendees = forms.CharField(label="الحضور", required=False, max_length=300)
    requested_tests = forms.CharField(label="الفحوصات المطلوبة", required=False, widget=_text(2),
                                      help_text="التحاليل والأشعة المطلوبة قبل الزيارة الجاية")
    # The next visit is booked for real (appointments, reminders), not just written down
    next_visit_on = forms.DateField(label="المتابعة القادمة", required=False,
                                    widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
                                    help_text="بيتحجز موعد «إعادة» ويظهر في المواعيد والتذكيرات")
    next_visit_at = forms.TimeField(label="الساعة", required=False, initial="10:00",
                                    widget=forms.TimeInput(format="%H:%M", attrs={"type": "time"}))

    @staticmethod
    def diagnosis_category(name):
        """The list group of a diagnosis ("" when typed freely / unknown)."""
        if not name:
            return ""
        # «أخرى» says nothing about the organ (typed diagnoses land there): look further
        listed = Diagnosis.objects.exclude(category=Diagnosis.Category.OTHER)
        found = listed.filter(name=name).values_list("category", flat=True).first()
        if not found and len(name) >= 4:  # a short entry ("سرطان الثدي" for "سرطان الثدي - Breast carcinoma")
            found = listed.filter(name__startswith=name).values_list("category", flat=True).first()
        return found or ""

    def __init__(self, *args, patient, editing=None, **kwargs):
        """`editing`: an exam corrected in place (no new exam, no new visit, its date kept);
        None: a new exam for today's visit."""
        from followups.models import FollowUp
        today_visit = (patient.followups.filter(scheduled_at__date=timezone.localdate())
                       .exclude(status__in=[FollowUp.VisitStatus.CANCELLED, FollowUp.VisitStatus.NO_SHOW])
                       .order_by("scheduled_at").first())
        initial = {
            "present_history": patient.present_history,
            "tumor_type": patient.tumor_type,
            "tumor_stage": patient.tumor_stage,
            "is_general_surgery": patient.is_general_surgery,
            "examined_on": timezone.localdate(),
            # today's visit type as reception recorded it; else the first exam on file is a كشف, later ones إعادة
            "visit_type": today_visit.visit_type if today_visit else (
                VisitType.REVISIT if patient.exams.exists() else VisitType.EXAM),
        }
        initial.update({name: getattr(patient, name)
                        for name in ONCOLOGY_FIELDS + SHEET_PATIENT_FIELDS + HISTORY_FIELDS})
        current = patient.current_decision  # carried forward until the doctor changes it
        if current:
            initial.update(surgical_decision=current.surgical_decision,
                           planned_procedure=current.planned_procedure, decision_notes=current.decision_notes)
        if initial["visit_type"] == VisitType.POSTOP:  # after the operation the plan is post-op follow-up
            initial.update(surgical_decision=ClinicalExam.SurgicalDecision.POSTOP_FOLLOWUP,
                           planned_procedure="", decision_notes="")
        # the operation a post-op visit follows: the one the visit was booked for, else the latest done
        initial["postop_surgery"] = self._followed_surgery(patient, today_visit)
        if editing:  # the exam as it was written
            initial.update(
                examined_on=timezone.localtime(editing.examined_at).date(), visit_type=editing.visit_type,
                findings=editing.findings, surgical_decision=editing.surgical_decision,
                planned_procedure=editing.planned_procedure, decision_notes=editing.decision_notes,
                requested_tests=editing.requested_tests,
            )
            first, _, rest = editing.findings.partition("\n")
            if editing.visit_type == VisitType.POSTOP and first.startswith(POSTOP_PREFIX):
                initial.update(postop_surgery=first[len(POSTOP_PREFIX):].strip(), findings=rest.strip())
        kwargs.setdefault("initial", initial)
        super().__init__(*args, **kwargs)
        self.patient = patient
        self.editing = editing
        if editing:  # a correction never moves the exam: its date is shown but can't be changed
            self.fields["examined_on"].disabled = True
            self.fields["examined_on"].help_text = "تعديل فقط: تاريخ الكشف ثابت"
        for name in ONCOLOGY_FIELDS + SHEET_PATIENT_FIELDS:
            self.fields[name] = Patient._meta.get_field(name).formfield(required=False)
        for name in HISTORY_FIELDS:  # step 1 with the complaint: free text + learning dropdown
            self.fields[name] = forms.CharField(
                label=Patient._meta.get_field(name).verbose_name, required=False,
                widget=PhraseTextarea(name, rows=2))
        self.fields["requested_tests"].widget = PhraseTextarea("requested_tests", rows=2)
        self.fields["tumor_location"].label = "الموقع"
        self.fields["tumor_side"].help_text = "بتتملي لوحدها لو كتبت Rt / Lt أو يمين / شمال في التشخيص"
        for name in ("chemotherapy_given", "radiotherapy_given"):
            self.fields[name].widget = _text(3)
        for name in ("treating_oncologist", "treating_center"):
            self.fields[name].widget = DatalistInput(options=distinct_values(Patient.objects.all(), name))
        self.fields["ki67"].widget.attrs.update({"min": 0, "max": 100})
        from clinical.models import TumorBoardDecision  # (clinical imports patients: import here)
        self.fields["tb_plan"].choices = [("", EMPTY_LABEL), *TumorBoardDecision.Plan.choices]
        self.fields["tb_meeting_date"].initial = timezone.localdate()
        self.fields["histology"].widget = DatalistInput(
            options=distinct_values(Patient.objects.all(), "histology", HISTOLOGY_SUGGESTIONS))
        self.setup_diagnosis()
        category = AREA_TO_CATEGORY.get(patient.complaint_area)
        if category:  # reception's general diagnosis: its group first in the list
            self.fields["tumor_type"].widget.attrs["data-prefer"] = tr(Diagnosis.Category(category).label)
        from surgeries.models import SurgeryType  # (surgeries imports patients: import here)
        self.fields["planned_procedure"].widget = DatalistInput(options=distinct_values(
            ClinicalExam.objects.all(), "planned_procedure",
            SurgeryType.objects.filter(is_active=True).order_by("name").values_list("name", flat=True)))
        self.fields["postop_surgery"].widget = DatalistInput(
            options=SurgeryType.objects.filter(is_active=True).order_by("name").values_list("name", flat=True),
            attrs={"placeholder": "مثال: استئصال جذري للثدي"})
        if self.is_postop():  # the exam box holds the notes
            self.fields["findings"].label = POSTOP_NOTES_LABEL
        # the mixin relabels blank choices at init; the oncology selects were added afterwards
        for name in ONCOLOGY_FIELDS + SHEET_PATIENT_FIELDS:
            field = self.fields[name]
            if isinstance(field, forms.ChoiceField) and name != "current_status":
                field.choices = [("", EMPTY_LABEL)] + [c for c in field.choices if c[0] != ""]
        # keep field order: history, exam, diagnosis, stage
        self.order_fields(["present_history", "examined_on", "visit_type", "findings", "tumor_type", "tumor_stage"])
        translate_form(self)  # fields added above, after the mixin's pass (English users)

    @staticmethod
    def _followed_surgery(patient, today_visit):
        surgery = getattr(today_visit, "related_surgery", None) or (
            patient.surgeries.filter(date__lte=timezone.now()).order_by("-date").first())
        return surgery.surgery_type.name if surgery else ""

    def is_postop(self):
        value = self.data.get("visit_type") if self.is_bound else self.initial.get("visit_type")
        return value == VisitType.POSTOP

    def clean_visit_type(self):
        return self.cleaned_data["visit_type"] or self.initial["visit_type"]

    def clean_current_status(self):
        return self.cleaned_data["current_status"] or self.patient.current_status

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("tb_plan") and not (cleaned.get("tb_decision") or "").strip():
            self.add_error("tb_decision", "اكتب قرار Tumor Board.")
        elif (cleaned.get("tb_decision") or "").strip() and not cleaned.get("tb_plan"):
            self.add_error("tb_plan", "اختار خطة Tumor Board.")
        day = cleaned.get("next_visit_on")
        if day:
            if day <= timezone.localdate():
                self.add_error("next_visit_on", "المتابعة القادمة لازم تكون بعد النهارده.")
            elif day.weekday() == 4:  # Friday: the clinic is closed (as in followups.plans)
                self.add_error("next_visit_on", "يوم الجمعة إجازة العيادة، اختار يوم تاني.")
        operation = " ".join((cleaned.get("postop_surgery") or "").split())
        if cleaned.get("visit_type") == VisitType.POSTOP and operation:  # «ما بعد <operation>» + notes
            notes = (cleaned.get("findings") or "").strip()
            cleaned["findings"] = f"{POSTOP_PREFIX}{operation}" + (f"\n{notes}" if notes else "")
        cleaned["present_history"] = append_dated(cleaned.get("present_history") or "", cleaned.get("new_symptoms") or "",
                                                  cleaned.get("examined_on") or timezone.localdate())
        return cleaned

    def clean_examined_on(self):
        day = self.cleaned_data["examined_on"] or timezone.localdate()
        if day > timezone.localdate():
            raise forms.ValidationError("تاريخ الكشف ماينفعش يكون بعد النهارده.")
        return day

    def save(self, doctor):
        d = self.cleaned_data
        p = self.patient
        for name in ["present_history", *HISTORY_FIELDS]:
            learn(name, getattr(p, name), d[name], category=self.diagnosis_category(d["tumor_type"]))
            setattr(p, name, d[name])
        p.tumor_type = d["tumor_type"]
        p.tumor_stage = d["tumor_stage"]
        p.is_general_surgery = d["is_general_surgery"]
        for name in ONCOLOGY_FIELDS + SHEET_PATIENT_FIELDS:
            value = d.get(name)
            setattr(p, name, "" if value is None and name != "ki67" else value)
        p.save(update_fields=["present_history", *HISTORY_FIELDS, "tumor_type", "tumor_stage", "is_general_surgery",
                              *ONCOLOGY_FIELDS, *SHEET_PATIENT_FIELDS, "updated_at"])
        self.remember_new_diagnosis()
        exam = None
        decision = {k: d[k].strip() if isinstance(d[k], str) else d[k]
                    for k in ("surgical_decision", "planned_procedure", "decision_notes", "requested_tests")}
        group = self.diagnosis_category(d["tumor_type"])
        learn("requested_tests", self.editing.requested_tests if self.editing else "", decision["requested_tests"],
              category=group)
        learn("findings", _without_postop(self.editing.findings if self.editing else ""),
              _without_postop(d["findings"]), category=group)
        self.tumor_board = self._record_tumor_board(d, doctor, decision)
        if self.editing:
            exam = self._update_exam(self.editing, d, decision)
        elif d["findings"].strip() or any(decision.values()):
            day = d["examined_on"]
            when = timezone.now() if day == timezone.localdate() else timezone.make_aware(
                datetime.combine(day, time(12, 0)))
            exam = ClinicalExam.objects.create(
                patient=p, doctor=doctor, examined_at=when, visit_type=d["visit_type"],
                findings=d["findings"].strip(), diagnosis=d["tumor_type"],
                visit=self._close_visit(day, when, doctor, d["visit_type"]), **decision,
            )
        self.next_visit = self._book_next_visit(d.get("next_visit_on"), d.get("next_visit_at"), doctor)
        return exam

    # Tumor Board plan -> surgical decision on this exam (when the doctor did not choose another one)
    TB_TO_DECISION = {
        "SURGERY": "OPERATE", "NEOADJUVANT": "NEOADJUVANT", "CHEMORADIATION": "NEOADJUVANT",
        "WORKUP": "AFTER_WORKUP", "PALLIATIVE": "NOT_OPERABLE", "SURVEILLANCE": "NO_SURGERY",
        "ADJUVANT": "NO_SURGERY", "RADIOTHERAPY": "NO_SURGERY", "HORMONAL": "NO_SURGERY",
    }

    def _record_tumor_board(self, d, doctor, decision):
        """Save the Tumor Board result and let it become the current decision: a pending
        «العرض على Tumor Board» (or no decision) is replaced by what the board decided."""
        if not d.get("tb_plan"):
            return None
        from clinical.models import TumorBoardDecision
        tb = TumorBoardDecision.objects.create(
            patient=self.patient, meeting_date=d.get("tb_meeting_date") or timezone.localdate(),
            plan=d["tb_plan"], decision=d["tb_decision"].strip(), attendees=d.get("tb_attendees", "").strip(),
            recorded_by=doctor,
        )
        if decision["surgical_decision"] in ("", ClinicalExam.SurgicalDecision.TUMOR_BOARD):
            decision["surgical_decision"] = self.TB_TO_DECISION.get(tb.plan, "")
            decision["decision_notes"] = decision["decision_notes"] or f"Tumor Board: {tb.decision}"
        return tb

    @staticmethod
    def _update_exam(exam, d, decision):
        """A correction: the same exam entry and its visit; the date changes only if the doctor
        changed it on the sheet."""
        day = d["examined_on"]
        if day != timezone.localtime(exam.examined_at).date():
            exam.examined_at = timezone.make_aware(datetime.combine(day, time(12, 0)))
        exam.visit_type = d["visit_type"]
        exam.findings = d["findings"].strip()
        exam.diagnosis = d["tumor_type"]
        for name, value in decision.items():
            setattr(exam, name, value)
        exam.save()
        if exam.visit and exam.visit.visit_type != exam.visit_type:
            exam.visit.visit_type = exam.visit_type
            exam.visit.save(update_fields=["visit_type"])
        return exam

    def _close_visit(self, day, when, doctor, visit_type):
        """The exam is the visit record: that day's visit (booked or walk-in) becomes «تمت»,
        or a completed visit is recorded when none was booked (counts in the statistics)."""
        from followups.models import FollowUp
        Status = FollowUp.VisitStatus
        visit = (self.patient.followups.filter(scheduled_at__date=day)
                 .exclude(status__in=[Status.CANCELLED, Status.NO_SHOW]).order_by("scheduled_at").first())
        if visit is None:
            return FollowUp.objects.create(patient=self.patient, doctor=doctor, scheduled_at=when,
                                           status=Status.COMPLETED, visit_type=visit_type)
        visit.status = Status.COMPLETED
        visit.visit_type = visit_type
        visit.doctor = visit.doctor or doctor
        visit.save(update_fields=["status", "visit_type", "doctor"])
        return visit

    def _book_next_visit(self, day, at, doctor):
        """«المتابعة القادمة»: a real appointment (إعادة), unless one is already booked that day."""
        if not day:
            return None
        from followups.models import FollowUp
        Status = FollowUp.VisitStatus
        if self.patient.followups.filter(scheduled_at__date=day).exclude(status=Status.CANCELLED).exists():
            return None
        return FollowUp.objects.create(
            patient=self.patient, doctor=doctor, visit_type=VisitType.REVISIT, status=Status.SCHEDULED,
            scheduled_at=timezone.make_aware(datetime.combine(day, at or time(10, 0))),
        )

