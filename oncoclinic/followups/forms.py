from django import forms
from django.contrib.auth import get_user_model

from oncoclinic_core.forms import ArabicEmptyLabelMixin
from surgeries.models import Surgery
from .models import FollowUp

DATETIME_WIDGET = dict(format="%Y-%m-%dT%H:%M", attrs={"type": "datetime-local"})


class FollowUpForm(ArabicEmptyLabelMixin, forms.ModelForm):
    class Meta:
        model = FollowUp
        fields = [
            "patient", "doctor", "scheduled_at", "status", "related_surgery",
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
