from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.utils import timezone
from django.db.models import Sum
from patients.models import Patient
from followups.models import FollowUp
from followups.views import annotate_waiting
from surgeries.models import Surgery
from billing.models import Payment

Status = FollowUp.VisitStatus


@login_required
def home(request):
    """Main dashboard: today's clinic flow, new patients, upcoming surgeries, revenue."""
    today = timezone.localdate()
    now = timezone.now()

    followups = annotate_waiting(list(
        FollowUp.objects.filter(scheduled_at__date=today)
        .select_related("patient", "doctor").order_by("scheduled_at")
    ), now)
    waiting = sorted(
        (f for f in followups if f.status == Status.CHECKED_IN),
        key=lambda f: f.checked_in_at or f.scheduled_at,
    )
    late = [f for f in followups if f.status == Status.SCHEDULED and f.scheduled_at < now - timedelta(minutes=15)]

    user = request.user
    context = {
        "today": today,
        "todays_followups": followups,
        "waiting": waiting,
        "with_doctor": [f for f in followups if f.status == Status.IN_CONSULTATION],
        "late": late,
        "status_choices": Status.choices,
        "booked_count": sum(1 for f in followups if f.status not in (Status.CANCELLED, Status.NO_SHOW)),
        "completed_count": sum(1 for f in followups if f.status == Status.COMPLETED),
        "new_patients_count": Patient.objects.filter(created_at__date=today).count(),
        "upcoming_surgeries": Surgery.objects.filter(date__gte=now)
            .select_related("patient", "surgery_type", "lead_surgeon").order_by("date")[:10],
        "total_patients": Patient.objects.count(),
        "show_revenue": user.is_superuser or user.role in (user.Role.ADMIN, user.Role.ACCOUNTANT),
        # Money actually collected today (payments), not invoices issued today
        "today_revenue": Payment.objects.filter(paid_at__date=today)
            .aggregate(total=Sum("amount"))["total"] or 0,
    }
    return render(request, "dashboard/home.html", context)
