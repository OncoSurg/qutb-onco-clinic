from django import forms
from django.contrib.auth import get_user_model

from oncoclinic_core.forms import ArabicEmptyLabelMixin, DatalistInput, distinct_values
from oncoclinic_core.i18n import translate_form
from patients.forms import MultipleFileField, save_uploads
from patients.models import PatientAttachment
from .models import Surgery, SurgeryAttachment, SurgeryType


class SurgeryForm(ArabicEmptyLabelMixin, forms.ModelForm):
    class Meta:
        model = Surgery
        fields = [
            "patient", "surgery_type", "date", "duration_minutes", "anesthesia_type",
            "hospital", "service_type",
            "lead_surgeon", "assistant_surgeons", "anesthesiologist",
            "pre_op_notes", "post_op_notes", "complications", "outcome", "pathology_sent",
        ]
        labels = {
            "patient": "المريض",
            "surgery_type": "نوع العملية",
            "anesthesia_type": "نوع التخدير",
        }
        widgets = {
            "date": forms.DateTimeInput(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"}),
            "duration_minutes": forms.NumberInput(attrs={"min": 5, "step": 5}),
            "assistant_surgeons": forms.CheckboxSelectMultiple,
            "pre_op_notes": forms.Textarea(attrs={"rows": 3}),
            "post_op_notes": forms.Textarea(attrs={"rows": 3}),
            "complications": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        User = get_user_model()
        doctors = User.objects.filter(role=User.Role.DOCTOR, is_active=True).order_by("first_name")
        self.fields["lead_surgeon"].queryset = doctors
        self.fields["assistant_surgeons"].queryset = doctors
        self.fields["patient"].queryset = self.fields["patient"].queryset.order_by("full_name")

        # Only active surgery types, but keep the current one when editing an old record
        types = SurgeryType.objects.filter(is_active=True)
        if self.instance.surgery_type_id:
            types = types | SurgeryType.objects.filter(pk=self.instance.surgery_type_id)
        self.fields["surgery_type"].queryset = types.order_by("name")
        self.fields["outcome"].widget = forms.Textarea(attrs={
            "rows": 2, "placeholder": "مثال: تمت بنجاح، استئصال كامل للورم بهوامش سليمة"})
        self.fields["outcome"].help_text = "اكتبها بكلامك · اتركها فارغة إلى أن تتم العملية"
        # suggestions keep hospital names spelled the same (statistics group on them)
        self.fields["hospital"].widget = DatalistInput(options=distinct_values(Surgery.objects.all(), "hospital"))
        self.fields["pathology_sent"].help_text = (
            "علّمها لو اتاخدت عينة واتبعتت للمعمل · تفضل «بانتظار النتيجة» لحد ما النتيجة تترفع")
        translate_form(self)  # labels and help set above, for English users

    def clean(self):
        cleaned = super().clean()
        lead = cleaned.get("lead_surgeon")
        assistants = cleaned.get("assistant_surgeons")
        if lead and assistants and lead in assistants:
            self.add_error("assistant_surgeons", "الجراح الرئيسي لا يمكن أن يكون ضمن الجراحين المساعدين.")
        return cleaned


class SurgeryAttachmentForm(forms.ModelForm):
    class Meta:
        model = SurgeryAttachment
        fields = ["title", "file"]
        labels = {"title": "عنوان المرفق", "file": "الملف"}


class PathologyResultForm(ArabicEmptyLabelMixin, forms.Form):
    """Upload the pathology report (reception or doctor) and/or link reports already on the patient file."""
    files = MultipleFileField(label="ملف النتيجة", required=False,
                              help_text="صورة أو PDF · لو التقرير أكتر من صفحة اختار كل الصفحات مرة واحدة")
    source = forms.ChoiceField(label="المصدر", choices=PatientAttachment.Source.choices,
                               initial=PatientAttachment.Source.CLINIC)
    test_date = forms.DateField(label="تاريخ التقرير", required=False,
                                widget=forms.DateInput(attrs={"type": "date"}))
    existing = forms.ModelMultipleChoiceField(
        label="أو اختر تقرير باثولوجي مرفوع قبل كده على ملف المريض", required=False,
        queryset=PatientAttachment.objects.none(), widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, surgery, **kwargs):
        super().__init__(*args, **kwargs)
        self.surgery = surgery
        self.fields["existing"].queryset = (
            surgery.patient.attachments.filter(attachment_type=PatientAttachment.AttachmentType.PATHOLOGY)
            .exclude(pk__in=surgery.pathology_files.values("pk")).order_by("-uploaded_at")
        )
        self.fields["existing"].label_from_instance = lambda a: f"{a.title} · رُفع {a.uploaded_at:%Y-%m-%d}"

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("files") and not cleaned.get("existing"):
            raise forms.ValidationError("اختار ملف النتيجة، أو تقرير مرفوع قبل كده.")
        return cleaned

    def save(self, user):
        d = self.cleaned_data
        s = self.surgery
        created = save_uploads(s.patient, d["files"], user, PatientAttachment.AttachmentType.PATHOLOGY,
                               d["source"], d["test_date"], f"نتيجة باثولوجي - {s.surgery_type.name}")
        files = [*created, *d["existing"]]
        s.pathology_files.add(*files)
        if not s.pathology_sent:
            s.pathology_sent = True
            s.save(update_fields=["pathology_sent"])
        return files


DEFAULT_RISKS = (
    "النزيف، العدوى وتأخر التئام الجرح، تجمع سوائل تحت الجرح، الألم بعد العملية، "
    "مضاعفات التخدير، الجلطات، والحاجة المحتملة إلى تدخل جراحي آخر أو نقل دم، "
    "بالإضافة إلى المضاعفات الخاصة بهذه العملية التي شرحها الطبيب."
)


class ConsentForm(forms.ModelForm):
    signed = forms.BooleanField(label="وقّع المريض (أو من ينوب عنه) على الإقرار الورقي", required=False)

    class Meta:
        model = Surgery
        fields = ["consent_risks", "consent_witness"]
        widgets = {"consent_risks": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["signed"].initial = bool(self.instance.consent_signed_at)
        if not self.instance.consent_risks:
            self.initial["consent_risks"] = DEFAULT_RISKS
