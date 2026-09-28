from django.conf import settings

# URL names of the "الحسابات" (accounts) section, used to highlight its nav link
FINANCE_PAGES = ("report", "expenses", "expense-create", "expense-update", "payees", "payout-create")


def clinic(request):
    """Clinic name and phone for printed pages (prescriptions, consent forms, invoices)."""
    return {"clinic_name": settings.CLINIC_NAME, "clinic_phone": settings.CLINIC_PHONE,
            "finance_pages": FINANCE_PAGES}
