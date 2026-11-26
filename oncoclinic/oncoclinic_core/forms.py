import json

from django import forms
from django.db.models import Count
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe

EMPTY_LABEL = "— اختر —"


def patient_label(patient):
    """Patient as shown in every dropdown: name, file number and phone."""
    return " · ".join(v for v in (patient.full_name, patient.file_number, patient.phone) if v)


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
        from .i18n import translate_form
        translate_form(self)  # English labels / choices for an English user (no-op in Arabic)


class DatalistInput(forms.TextInput):
    """Text input with suggestions (<datalist>): free typing stays allowed, but picking a
    suggestion keeps spellings consistent, which the statistics depend on."""

    def __init__(self, options=(), attrs=None):
        super().__init__(attrs)
        self.options = list(options)

    def render(self, name, value, attrs=None, renderer=None):
        attrs = dict(attrs or {})
        list_id = f"{attrs.get('id') or 'id_' + name}-options"
        attrs.update({"list": list_id, "autocomplete": "off"})
        html = super().render(name, value, attrs, renderer)
        options = format_html_join("", '<option value="{}">', ((o,) for o in self.options))
        return html + format_html('<datalist id="{}">{}</datalist>', list_id, options)


class DiagnosisInput(forms.TextInput):
    """Searchable diagnosis list (patients/static/patients/diagnosis_picker.js): typing two letters (Arabic or
    English) filters the list; focusing an empty box shows it all, grouped. Free typing stays
    allowed for a diagnosis that is not in the list yet."""

    def __init__(self, groups=(), attrs=None):
        super().__init__({"autocomplete": "off", "placeholder": "اكتب أول حرفين من التشخيص (عربي أو English)",
                          **(attrs or {})})
        self.groups = list(groups)  # [(group label, [names...], general-surgery flag or None), ...]

    def render(self, name, value, attrs=None, renderer=None):
        html = super().render(name, value, attrs, renderer)
        from .i18n import tr
        data = [{"group": tr(g[0]), "items": g[1], "gs": g[2] if len(g) > 2 else None,
                 "code": g[3] if len(g) > 3 else ""} for g in self.groups]
        # like json_script, but Arabic stays readable (and smaller) instead of \uXXXX escapes
        payload = json.dumps(data, ensure_ascii=False)
        for char, escaped in (("&", "\\u0026"), ("<", "\\u003C"), (">", "\\u003E")):
            payload = payload.replace(char, escaped)
        return format_html('<div class="dx-picker">{}<script type="application/json">{}</script></div>',
                           html, mark_safe(payload))


def distinct_values(queryset, field, extra=()):
    """Suggestions: the given defaults first, then values already used (most frequent first)."""
    used = (queryset.exclude(**{field: ""}).order_by().values(field)
            .annotate(n=Count("pk")).order_by("-n", field))
    return list(dict.fromkeys([*extra, *(row[field] for row in used)]))
