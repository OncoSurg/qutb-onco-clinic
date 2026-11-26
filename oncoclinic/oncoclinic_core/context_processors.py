from django.conf import settings

# URL names of the "الحسابات" (accounts) section, used to highlight its nav link
FINANCE_PAGES = ("report", "expenses", "expense-create", "expense-update", "payees", "payout-create")


def clinic(request):
    """Clinic name and phone for printed pages (prescriptions, consent forms, invoices)."""
    from .i18n import is_en
    from .i18n_en import EN, JS_KEYS
    en = is_en()
    return {"clinic_name": settings.CLINIC_NAME, "clinic_phone": settings.CLINIC_PHONE,
            "finance_pages": FINANCE_PAGES, "ui_en": en,
            # the page scripts' own text (window.t), only for English users
            "ui_js_tr": {k: EN[k] for k in JS_KEYS} if en else {}}
