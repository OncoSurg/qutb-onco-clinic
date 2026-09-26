from django import forms

EMPTY_LABEL = "— اختر —"


def patient_label(patient):
    """Patient as shown in every dropdown: name, file number and phone."""
    return f"{patient.full_name} · {patient.file_number} · {patient.phone}"


class ArabicEmptyLabelMixin:
    """Replace Django's untranslated blank choice ("- Select an option -") with an Arabic one,
    and label every patient dropdown with name, file number and phone."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        patient_field = self.fields.get("patient")
        if isinstance(patient_field, forms.ModelChoiceField):
            patient_field.label_from_instance = patient_label
        for field in self.fields.values():
            if isinstance(field, forms.ModelChoiceField):
                if field.empty_label is not None:
                    field.empty_label = EMPTY_LABEL
            elif isinstance(field, forms.ChoiceField):
                choices = list(field.choices)
                if choices and choices[0][0] == "":
                    field.choices = [("", EMPTY_LABEL)] + choices[1:]
