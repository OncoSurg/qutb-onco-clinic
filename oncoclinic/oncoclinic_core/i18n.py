"""English for users who chose it (User.language = "en"), without gettext tools.

The Arabic text in the code and templates is the key; `i18n_en.EN` holds its English. A string
not in the dictionary stays Arabic, so pages can be translated one at a time. Text people typed
(history, findings, names) is never passed through here.

- Python: `tr("…")` at request time (messages, errors), `tr_lazy("…")` for class-level labels.
- Templates (built in, no {% load %}): `{% tr "…" %}`, `{% tr "… {0} …" value %}`, `{{ value|tr }}`.
- Forms: `translate_form(form)` relabels labels, help texts, choices and placeholders.
"""
from django.utils import translation
from django.utils.functional import lazy

from .i18n_en import EN


def is_en():
    return (translation.get_language() or "ar").startswith("en")


def tr(text):
    if not text or not is_en():
        return text
    key = str(text)
    return EN.get(key) or EN.get(key.strip()) or key


tr_lazy = lazy(tr, str)


def english_part(name):
    """«سرطان الثدي - Breast carcinoma» -> «Breast carcinoma» in English (else the name as stored)."""
    if is_en() and " - " in (name or ""):
        tail = name.rsplit(" - ", 1)[1].strip()
        if tail and tail.isascii():
            return tail
    return name


def _choices(choices):
    out = []
    for value, label in choices:
        if isinstance(label, (list, tuple)):  # an optgroup
            out.append((tr(value), _choices(label)))
        else:
            out.append((value, tr(label)))
    return out


def translate_form(form):
    """English labels, help texts, choices and placeholders for an English user (no-op in Arabic)."""
    if not is_en():
        return form
    for field in form.fields.values():
        field.label = tr(field.label)
        field.help_text = tr(field.help_text)
        if hasattr(field, "choices") and not hasattr(field, "queryset"):
            field.choices = _choices(list(field.choices))
        placeholder = field.widget.attrs.get("placeholder")
        if placeholder:
            field.widget.attrs["placeholder"] = tr(placeholder)
        if getattr(field, "empty_label", None):
            field.empty_label = tr(field.empty_label)
    return form
