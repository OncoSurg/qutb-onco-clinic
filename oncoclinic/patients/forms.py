from pathlib import Path

from django import forms
from django.utils import timezone

from oncoclinic_core.forms import EMPTY_LABEL, ArabicEmptyLabelMixin, DatalistInput, distinct_values
from .models import Diagnosis, Patient, PatientAttachment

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


# --- diagnosis dropdown -------------------------------------------------------------------

def diagnosis_choices(current=""):
    """Grouped choices (<optgroup> per organ) from the active diagnosis list; keeps a current
    value that is not in the list so editing an old record never loses it."""
    groups = {}
    names = set()
    for d in Diagnosis.objects.filter(is_active=True):
        groups.setdefault(d.get_category_display(), []).append((d.name, d.name))
        names.add(d.name)
    choices = [("", EMPTY_LABEL)]
    if current and current not in names:
        choices.append((current, current))
    return choices + list(groups.items())


class DiagnosisChoiceMixin:
    """Turns `tumor_type` into a dropdown, with a text box for a diagnosis missing from the list
    (that one is added to the list on save)."""

    def setup_diagnosis(self, current=""):
        self.fields["tumor_type"] = forms.ChoiceField(
            label="التشخيص", required=False, choices=diagnosis_choices(current),
        )
        self.fields["new_diagnosis"] = forms.CharField(
            label="أو اكتب تشخيصًا غير موجود في القائمة", required=False, max_length=200,
            help_text="يُحفظ للمريض ويُضاف إلى القائمة لاستخدامه بعد ذلك",
        )

    def resolve_diagnosis(self, cleaned):
        new = (cleaned.get("new_diagnosis") or "").strip()
        if new:
            cleaned["tumor_type"] = new
        return cleaned

    def remember_new_diagnosis(self):
        new = (self.cleaned_data.get("new_diagnosis") or "").strip()
        if new:
            Diagnosis.objects.get_or_create(
                name=new[:200], defaults={"category": Diagnosis.Category.OTHER, "sort_order": 500}
            )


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
                raise forms.ValidationError("اختر ملفًا واحدًا على الأقل.")
            return []
        cleaned = [super(MultipleFileField, self).clean(f, initial) for f in files]
        for f in cleaned:
            ext = Path(f.name).suffix.lower().lstrip(".")
            if ext not in UPLOAD_EXTENSIONS:
                raise forms.ValidationError(f"الملف «{f.name}» غير مسموح. المسموح: صور، PDF، Word.")
            if f.size > UPLOAD_MAX_MB * 1024 * 1024:
                raise forms.ValidationError(f"الملف «{f.name}» أكبر من {UPLOAD_MAX_MB} ميجا.")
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

class PatientForm(DiagnosisChoiceMixin, ArabicEmptyLabelMixin, forms.ModelForm):
    # Form sections, in the order they appear on the register/edit screen
    SECTIONS = [
        ("البيانات الأساسية", ["full_name", "national_id", "birth_date", "gender", "phone", "email",
                               "area", "referring_doctor", "address"]),
        ("التاريخ المرضي", ["chronic_diseases", "allergies", "current_medications", "family_cancer_history"]),
        ("بيانات الورم", ["tumor_type", "new_diagnosis", "tumor_stage", "tumor_location", "current_status"]),
        ("العلاج الأورامي", ["treating_oncologist", "treating_center", "chemotherapy_given", "radiotherapy_given"]),
        ("التحاليل والأشعات", ["upload_files", "upload_type", "upload_source"]),  # registration only
    ]

    class Meta:
        model = Patient
        fields = [
            "full_name", "national_id", "birth_date", "gender", "phone", "email",
            "area", "referring_doctor", "address",
            "chronic_diseases", "allergies", "current_medications", "family_cancer_history",
            "tumor_type", "tumor_stage", "tumor_location", "current_status",
            "treating_oncologist", "treating_center", "chemotherapy_given", "radiotherapy_given",
        ]
        widgets = {
            "birth_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "address": _text(2),
            "chronic_diseases": _text(),
            "allergies": _text(2),
            "current_medications": _text(),
            "family_cancer_history": _text(2),
            "chemotherapy_given": _text(4),
            "radiotherapy_given": _text(4),
        }

    def __init__(self, *args, with_uploads=False, **kwargs):
        super().__init__(*args, **kwargs)
        # Suggestions keep spellings consistent so statistics can group them
        suggest = {
            "area": BENI_SUEF_AREAS,
            "referring_doctor": (),
            "treating_oncologist": (),
            "treating_center": (),
        }
        for name, defaults in suggest.items():
            field = self.fields[name]
            field.widget = DatalistInput(
                options=distinct_values(Patient.objects.all(), name, defaults),
                attrs=field.widget.attrs,
            )
            field.widget.is_required = field.required
        self.setup_diagnosis(self.instance.tumor_type)

        if with_uploads:
            self.fields["upload_files"] = MultipleFileField(
                label="ملفات التحاليل والأشعات", required=False,
                help_text="اختياري · صور أو PDF · يمكن اختيار أكثر من ملف",
            )
            self.fields["upload_type"] = forms.ChoiceField(
                label="النوع", choices=PatientAttachment.AttachmentType.choices,
                initial=PatientAttachment.AttachmentType.LAB,
            )
            self.fields["upload_source"] = forms.ChoiceField(
                label="المصدر", choices=PatientAttachment.Source.choices,
                initial=PatientAttachment.Source.CLINIC,
            )

    def clean_national_id(self):
        national_id = self.cleaned_data["national_id"].strip()
        duplicate = Patient.objects.filter(national_id=national_id).exclude(pk=self.instance.pk).first()
        if duplicate:
            raise forms.ValidationError(
                f"الرقم القومي مسجل بالفعل للمريض {duplicate.full_name} (رقم الملف {duplicate.file_number})."
            )
        return national_id

    def clean(self):
        return self.resolve_diagnosis(super().clean())

    def save(self, commit=True):
        patient = super().save(commit=commit)
        if commit:
            self.remember_new_diagnosis()
        return patient

    def sections(self):
        return [
            (title, [self[name] for name in names if name in self.fields])
            for title, names in self.SECTIONS
            if any(name in self.fields for name in names)
        ]


# --- doctor's exam sheet -------------------------------------------------------------------

ONCOLOGY_FIELDS = ["tnm_basis", "tnm_t", "tnm_n", "tnm_m", "histology", "grade",
                   "er_status", "pr_status", "her2_status", "ki67", "pathology_ref"]


class ExamSheetForm(DiagnosisChoiceMixin, ArabicEmptyLabelMixin, forms.Form):
    """1) history (kept on the patient) 2) today's clinical exam (a new dated entry), diagnosis,
    stage and structured oncology data (TNM, pathology, receptors)."""
    present_history = forms.CharField(
        label="التاريخ المرضي", required=False, widget=_text(6),
        help_text="الشكوى وتطور المرض · يُحفظ في ملف المريض ويمكن تعديله في كل كشف",
    )
    findings = forms.CharField(
        label="الفحص السريري (كشف اليوم)", required=False, widget=_text(6),
        help_text="يُحفظ ككشف جديد بتاريخ اليوم واسمك · الكشوفات السابقة تظهر أسفل الصفحة",
    )
    tumor_stage = forms.CharField(label="المرحلة (Stage)", required=False, max_length=50)

    def __init__(self, *args, patient, **kwargs):
        initial = {
            "present_history": patient.present_history,
            "tumor_type": patient.tumor_type,
            "tumor_stage": patient.tumor_stage,
        }
        initial.update({name: getattr(patient, name) for name in ONCOLOGY_FIELDS})
        kwargs.setdefault("initial", initial)
        super().__init__(*args, **kwargs)
        self.patient = patient
        for name in ONCOLOGY_FIELDS:
            self.fields[name] = Patient._meta.get_field(name).formfield(required=False)
        self.fields["ki67"].widget.attrs.update({"min": 0, "max": 100})
        self.fields["histology"].widget = DatalistInput(
            options=distinct_values(Patient.objects.all(), "histology", HISTOLOGY_SUGGESTIONS))
        self.setup_diagnosis(patient.tumor_type)
        # the mixin relabels blank choices at init; the oncology selects were added afterwards
        for name in ONCOLOGY_FIELDS:
            field = self.fields[name]
            if isinstance(field, forms.ChoiceField):
                field.choices = [("", EMPTY_LABEL)] + [c for c in field.choices if c[0] != ""]
        # keep field order: history, exam, diagnosis, new diagnosis, stage
        self.order_fields(["present_history", "findings", "tumor_type", "new_diagnosis", "tumor_stage"])

    def clean(self):
        cleaned = self.resolve_diagnosis(super().clean())
        return cleaned

    def save(self, doctor):
        from .models import ClinicalExam

        d = self.cleaned_data
        p = self.patient
        p.present_history = d["present_history"]
        p.tumor_type = d["tumor_type"]
        p.tumor_stage = d["tumor_stage"]
        for name in ONCOLOGY_FIELDS:
            value = d.get(name)
            setattr(p, name, "" if value is None and name != "ki67" else value)
        p.save(update_fields=["present_history", "tumor_type", "tumor_stage", *ONCOLOGY_FIELDS, "updated_at"])
        self.remember_new_diagnosis()
        exam = None
        if d["findings"].strip():
            exam = ClinicalExam.objects.create(
                patient=p, doctor=doctor, examined_at=timezone.now(),
                findings=d["findings"].strip(), diagnosis=d["tumor_type"],
            )
        return exam

