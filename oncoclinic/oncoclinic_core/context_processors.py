from django.conf import settings


def clinic(request):
    """Clinic name and phone for printed pages (prescriptions, consent forms, invoices)."""
    return {"clinic_name": settings.CLINIC_NAME, "clinic_phone": settings.CLINIC_PHONE}
