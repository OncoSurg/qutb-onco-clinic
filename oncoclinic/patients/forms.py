from django import forms

from oncoclinic_core.forms import ArabicEmptyLabelMixin
from .models import Patient, PatientAttachment


def _text(rows=3):
    return forms.Textarea(attrs={"rows": rows})


class PatientForm(ArabicEmptyLabelMixin, forms.ModelForm):
    # Form sections, in the order they appear on the register/edit screen
    SECTIONS = [
        ("البيانات الأساسية", ["full_name", "national_id", "birth_date", "gender", "phone", "email", "address"]),
        ("التاريخ المرضي", ["chronic_diseases", "allergies", "current_medications", "family_cancer_history"]),
        ("بيانات الورم", ["tumor_type", "tumor_stage", "tumor_location", "current_status"]),
        ("العلاج الأورامي", ["treating_oncologist", "treating_center", "chemotherapy_given", "radiotherapy_given"]),
    ]

    class Meta:
        model = Patient
        fields = [
            "full_name", "national_id", "birth_date", "gender", "phone", "email", "address",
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

    def clean_national_id(self):
        national_id = self.cleaned_data["national_id"].strip()
        duplicate = Patient.objects.filter(national_id=national_id).exclude(pk=self.instance.pk).first()
        if duplicate:
            raise forms.ValidationError(
                f"الرقم القومي مسجل بالفعل للمريض {duplicate.full_name} (رقم الملف {duplicate.file_number})."
            )
        return national_id

    def sections(self):
        return [(title, [self[name] for name in names]) for title, names in self.SECTIONS]


class PatientAttachmentForm(ArabicEmptyLabelMixin, forms.ModelForm):
    class Meta:
        model = PatientAttachment
        fields = ["attachment_type", "title", "file"]
        labels = {"attachment_type": "نوع المرفق", "file": "الملف"}
