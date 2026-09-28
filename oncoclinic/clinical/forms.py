from django import forms
from django.forms import BaseInlineFormSet, inlineformset_factory

from oncoclinic_core.forms import ArabicEmptyLabelMixin, DiagnosisInput
from .models import Drug, Prescription, PrescriptionItem, TumorBoardDecision


class PrescriptionForm(forms.ModelForm):
    class Meta:
        model = Prescription
        fields = ["diagnosis", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from patients.forms import diagnosis_groups
        self.fields["diagnosis"].widget = DiagnosisInput(groups=diagnosis_groups())


class PrescriptionItemForm(forms.ModelForm):
    class Meta:
        model = PrescriptionItem
        fields = ["drug_name", "dose", "duration", "instructions"]
        widgets = {
            # one shared <datalist id="drug-options"> on the page; JS fills dose/duration on pick
            "drug_name": forms.TextInput(attrs={"list": "drug-options", "autocomplete": "off", "class": "drug"}),
            "dose": forms.TextInput(attrs={"class": "dose"}),
            "duration": forms.TextInput(attrs={"class": "duration"}),
        }


class BaseItemFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        kept = [f for f in self.forms if f.cleaned_data and not f.cleaned_data.get("DELETE")
                and f.cleaned_data.get("drug_name")]
        if not kept:
            raise forms.ValidationError("اكتب دواءً واحدًا على الأقل.")

    def save(self, commit=True):
        items = super().save(commit=False)
        labels = {d.label: d for d in Drug.objects.filter(is_active=True)}
        for order, item in enumerate(items):
            item.drug = labels.get(item.drug_name)  # link to the list when picked from it
            item.order = order
            if commit:
                item.save()
        for obj in self.deleted_objects:
            obj.delete()
        return items


def item_formset(extra):
    return inlineformset_factory(
        Prescription, PrescriptionItem, form=PrescriptionItemForm, formset=BaseItemFormSet,
        extra=extra, can_delete=True,
    )


class TumorBoardForm(ArabicEmptyLabelMixin, forms.ModelForm):
    class Meta:
        model = TumorBoardDecision
        fields = ["meeting_date", "plan", "decision", "attendees"]
        widgets = {
            "meeting_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "decision": forms.Textarea(attrs={"rows": 3}),
        }
