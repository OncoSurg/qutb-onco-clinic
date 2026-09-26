from django import template

register = template.Library()


@register.filter
def person(user, empty="—"):
    """A user's display name; safe when the user is missing (null FK). {{ f.doctor|person }}"""
    if not user:
        return empty
    return user.get_full_name() or user.username
