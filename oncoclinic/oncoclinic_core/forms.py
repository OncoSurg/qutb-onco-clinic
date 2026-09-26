from django import forms

EMPTY_LABEL = "— اختر —"


class ArabicEmptyLabelMixin:
    """Replace Django's untranslated blank choice ("- Select an option -") with an Arabic one."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if isinstance(field, forms.ModelChoiceField):
                if field.empty_label is not None:
                    field.empty_label = EMPTY_LABEL
            elif isinstance(field, forms.ChoiceField):
                choices = list(field.choices)
                if choices and choices[0][0] == "":
                    field.choices = [("", EMPTY_LABEL)] + choices[1:]
