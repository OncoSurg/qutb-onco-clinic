from .permissions import CAPABILITIES, has_capability


def capabilities(request):
    """`can.patients_edit`, `can.billing_finance`, ... for templates."""
    user = getattr(request, "user", None)
    if user is None:
        return {"can": {}}
    return {"can": {cap.replace(".", "_"): has_capability(user, cap) for cap in CAPABILITIES}}
