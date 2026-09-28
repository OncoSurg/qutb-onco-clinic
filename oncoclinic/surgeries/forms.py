from django import forms
from django.contrib.auth import get_user_model

from oncoclinic_core.forms import ArabicEmptyLabelMixin
from .models import Surgery, SurgeryAttachment, SurgeryType


class SurgeryForm(ArabicEmptyLabelMixin, forms.ModelForm):
    class Meta:
        model = Surgery
        fields = [
            "patient", "surgery_type", "date", "duration_minutes", "anesthesia_type",
            "lead_surgeon", "assistant_surgeons", "anesthesiologist",
            "pre_op_notes", "post_op_notes", "complications", "outcome",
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
        self.fields["outcome"].help_text = "اتركها فارغة إلى أن تتم العملية"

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
