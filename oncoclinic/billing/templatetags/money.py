from django import template
from django.template.defaultfilters import floatformat

register = template.Library()


@register.filter
def money(value):
    """40000 -> "40,000"; 1250.5 -> "1,250.50" (grouping applied only here, not site-wide)."""
    if value in (None, ""):
        return ""
    return floatformat(value, "-2g")
