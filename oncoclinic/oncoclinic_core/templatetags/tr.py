"""Template side of oncoclinic_core.i18n (registered as a builtin: no {% load %} needed)."""
from django import template

from oncoclinic_core.i18n import english_part, is_en, tr as translate

register = template.Library()


@register.simple_tag(name="tr")
def tr_tag(text, *values):
    """{% tr "نص" %} or {% tr "كشف بتاريخ {0}" day %}: translated, then the values put in."""
    text = translate(text)
    return text.format(*values) if values else text


@register.filter(name="tr")
def tr_filter(value):
    return translate(value)


@register.filter
def dx(value):
    """A diagnosis «عربي - English»: the English part for an English user."""
    return english_part(value)


@register.simple_tag
def ui_en():
    return is_en()


@register.filter
def or_tr(value, fallback):
    """{{ x|or_tr:"لا يوجد" }}: the value, or the (translated) fallback when it's empty."""
    return value if value not in (None, "") else translate(fallback)
