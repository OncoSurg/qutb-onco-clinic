"""Role-based access: one table of capabilities per role.

Use in views:      @role_required("billing.edit")
Use in templates:  {% if can.billing_edit %} ... {% endif %}   (see context_processors.capabilities)
Superusers can do everything.
"""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from .models import User

R = User.Role
ALL = {R.ADMIN, R.DOCTOR, R.RECEPTION, R.ACCOUNTANT}
CLINICAL = {R.ADMIN, R.DOCTOR, R.RECEPTION}

CAPABILITIES = {
    "patients.view": ALL,
    "patients.edit": CLINICAL,
    "patients.medical": CLINICAL,          # diagnosis, history, treatment, attachments
    "patients.clinical": {R.ADMIN, R.DOCTOR},  # exam sheet: write history, clinical exam, diagnosis
    "followups.view": CLINICAL,
    "followups.book": CLINICAL,            # book, reschedule, change status
    "followups.clinical": {R.ADMIN, R.DOCTOR},  # visit notes, tests, results, recommendations
    "surgeries.view": CLINICAL,
    "surgeries.edit": {R.ADMIN, R.DOCTOR},
    "billing.view": {R.ADMIN, R.RECEPTION, R.ACCOUNTANT},
    "billing.create": {R.ADMIN, R.RECEPTION, R.ACCOUNTANT},  # issue invoices, record payments
    "billing.edit": {R.ADMIN, R.ACCOUNTANT},                 # change items after issue
    "billing.finance": {R.ADMIN, R.ACCOUNTANT},              # revenue totals, payout breakdown
    "stats.view": {R.ADMIN, R.DOCTOR},                       # clinic statistics (aggregates only)
}


def has_capability(user, capability):
    if not user.is_authenticated or not user.is_active:
        return False
    if user.is_superuser:
        return True
    return getattr(user, "role", None) in CAPABILITIES[capability]


def role_required(capability):
    """login_required + capability check; shows the Arabic 403 page otherwise."""
    def decorator(view):
        @login_required
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not has_capability(request.user, capability):
                raise PermissionDenied
            return view(request, *args, **kwargs)
        return wrapped
    return decorator
