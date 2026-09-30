from django import forms
from django.contrib.auth import get_user_model

from oncoclinic_core.forms import EMPTY_LABEL, ArabicEmptyLabelMixin
from .plans import DEFAULT_TESTS, PROTOCOLS, WOUND_CHECK_DAYS
from surgeries.models import Surgery
from patients.models import ClinicalExam, Patient, VisitType
from .models import FollowUp

DATETIME_WIDGET = dict(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"})


class FollowUpForm(ArabicEmptyLabelMixin, forms.ModelForm):
    class Meta:
        model = FollowUp
        fields = [
            "patient", "doctor", "scheduled_at", "visit_type", "status", "related_surgery",
            "visit_notes", "requested_tests", "results", "recommendations",
            "patient_trend", "next_followup_date",
        ]
        labels = {"patient": "المريض", "status": "حالة الموعد"}
        widgets = {
            "scheduled_at": forms.DateTimeInput(**DATETIME_WIDGET),
            "next_followup_date": forms.DateTimeInput(**DATETIME_WIDGET),
            "visit_notes": forms.Textarea(attrs={"rows": 3}),
            "requested_tests": forms.Textarea(attrs={"rows": 2}),
            "results": forms.Textarea(attrs={"rows": 2}),
            "recommendations": forms.Textarea(attrs={"rows": 2}),
        }

    CLINICAL_FIELDS = ["visit_notes", "requested_tests", "results", "recommendations", "patient_trend"]

    def __init__(self, *args, clinical=True, **kwargs):
        super().__init__(*args, **kwargs)
        if not clinical:
            # Removed fields are neither shown nor saved, so existing notes stay untouched
            for name in self.CLINICAL_FIELDS:
                del self.fields[name]
        User = get_user_model()
        self.fields["doctor"].queryset = User.objects.filter(role=User.Role.DOCTOR, is_active=True)
        self.fields["patient"].queryset = self.fields["patient"].queryset.order_by("full_name")

        # Only this patient's surgeries can be linked
        patient_id = self.data.get("patient") or self.initial.get("patient") or self.instance.patient_id
        patient_id = getattr(patient_id, "pk", patient_id)
        surgeries = Surgery.objects.select_related("surgery_type")
        self.fields["related_surgery"].queryset = (
            surgeries.filter(patient_id=patient_id) if patient_id else surgeries.none()
        )
        self.fields["visit_type"].required = False  # quick edits that don't send it keep the current value
        self.new_patient = None
        if not self.instance.pk:
            # booking a first-time caller: name + phone open a file now (completed at the visit)
            self.fields["patient"].required = False
            self.fields["new_patient_name"] = forms.CharField(
                label="أو مريض جديد: الاسم", required=False, max_length=200,
                help_text="لو المريض مش متسجّل: اكتب اسمه وتليفونه، وبيتفتحله ملف مع الحجز")
            self.fields["new_patient_phone"] = forms.CharField(label="تليفون المريض الجديد", required=False,
                                                               max_length=20)
        if not self.instance.pk and "visit_type" not in self.initial and patient_id:
            seen = (FollowUp.objects.filter(patient_id=patient_id).exists()
                    or ClinicalExam.objects.filter(patient_id=patient_id).exists())
            self.initial["visit_type"] = VisitType.REVISIT if seen else VisitType.EXAM


    def clean_visit_type(self):
        return self.cleaned_data["visit_type"] or self.instance.visit_type or VisitType.EXAM

    def clean(self):
        cleaned = super().clean()
        if "new_patient_name" not in self.fields or cleaned.get("patient"):
            return cleaned
        name = (cleaned.get("new_patient_name") or "").strip()
        phone = (cleaned.get("new_patient_phone") or "").strip()
        if not name:
            self.add_error("patient", "اختار المريض من القايمة، أو اكتب اسم مريض جديد تحت.")
            return cleaned
        same = Patient.objects.filter(phone=phone).first() if phone else None
        if same:
            self.add_error("new_patient_phone", f"التليفون ده متسجّل للمريض {same.full_name} (رقم الملف "
                                                f"{same.file_number}). اختاره من قايمة المرضى بدل ما تعمله ملف جديد.")
        self.new_patient = {"full_name": name, "phone": phone}
        return cleaned

    def _get_validation_exclusions(self):
        # a new patient is created by the view after validation: don't require the patient yet
        exclusions = super()._get_validation_exclusions()
        if getattr(self, "new_patient", None):
            exclusions.add("patient")
        return exclusions


class FollowUpPlanForm(ArabicEmptyLabelMixin, forms.Form):
    protocol = forms.ChoiceField(label="البروتوكول", choices=[(k, v[0]) for k, v in PROTOCOLS.items()],
                                 initial="3m2y_6m5y")
    every = forms.IntegerField(label="كل كم شهر (للمخصّص)", min_value=1, max_value=24, required=False, initial=3)
    count = forms.IntegerField(label="عدد الزيارات (للمخصّص)", min_value=1, max_value=30, required=False, initial=4)
    wound_check = forms.BooleanField(label=f"زيارة متابعة الجرح بعد {WOUND_CHECK_DAYS} أيام من العملية",
                                     required=False, initial=True)
    at = forms.TimeField(label="وقت المواعيد", initial="10:00", widget=forms.TimeInput(attrs={"type": "time"}))
    doctor = forms.ModelChoiceField(label="الطبيب", queryset=None, required=False)
    tests = forms.CharField(label="التحاليل والأشعة المطلوبة في كل زيارة", required=False,
                            initial=DEFAULT_TESTS, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        User = get_user_model()
        self.fields["doctor"].queryset = User.objects.filter(role=User.Role.DOCTOR, is_active=True)
        self.fields["doctor"].empty_label = EMPTY_LABEL

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("protocol") == "custom" and not (cleaned.get("every") and cleaned.get("count")):
            raise forms.ValidationError("للبروتوكول المخصّص حدّد كل كم شهر وعدد الزيارات.")
        return cleaned
