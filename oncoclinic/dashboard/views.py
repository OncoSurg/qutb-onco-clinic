from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.db.models import Sum
from patients.models import Patient
from followups.models import FollowUp
from followups.views import annotate_waiting
from surgeries.models import Surgery
from billing.models import Invoice, Payment
from billing.visits import annotate_fees
from billing.views import with_totals
from billing.reports import parse_period
from accounts.permissions import role_required
from .excel import stats_workbook
from .stats import build_stats

Status = FollowUp.VisitStatus


@login_required
def home(request):
    """Main dashboard: today's clinic flow, new patients, upcoming surgeries, revenue."""
    today = timezone.localdate()
    now = timezone.now()

    followups = annotate_fees(annotate_waiting(list(
        FollowUp.objects.filter(scheduled_at__date=today)
        .select_related("patient", "doctor").order_by("scheduled_at")
    ), now))
    # One list, each patient with their state: who is with the doctor and who waits come first
    # (waiting in arrival order), then late and booked by time, then done, then no-show / cancelled
    order = {Status.IN_CONSULTATION: 0, Status.CHECKED_IN: 1, Status.SCHEDULED: 2, Status.COMPLETED: 3,
             Status.NO_SHOW: 4, Status.CANCELLED: 5}
    def rank(f):
        arrived = f.status == Status.CHECKED_IN and f.checked_in_at
        return order.get(f.status, 9), (f.checked_in_at if arrived else f.scheduled_at)
    followups.sort(key=rank)

    user = request.user
    context = {
        "today": today,
        "todays_followups": followups,
        "waiting_count": sum(1 for f in followups if f.status == Status.CHECKED_IN),
        "status_choices": Status.choices,
        "booked_count": sum(1 for f in followups if f.status not in (Status.CANCELLED, Status.NO_SHOW)),
        "completed_count": sum(1 for f in followups if f.status == Status.COMPLETED),
        "new_patients_count": Patient.objects.filter(registered_on=today).count(),
        "upcoming_surgeries": Surgery.objects.filter(date__gte=now)
            .select_related("patient", "surgery_type", "lead_surgeon").order_by("date")[:10],
        "total_patients": Patient.objects.count(),
        "open_invoices": None,
    }
    if user.can("followups.book"):
        tomorrow = FollowUp.objects.filter(
            scheduled_at__date=today + timedelta(days=1), status=Status.SCHEDULED)
        context["reminders_total"] = tomorrow.count()
        context["reminders_pending"] = tomorrow.filter(reminder_sent=False).count()
    if user.can("billing.view"):
        open_qs = with_totals(Invoice.objects.exclude(payment_status=Invoice.PaymentStatus.PAID))
        context["open_invoices"] = open_qs.select_related("patient").order_by("-created_at")[:10]
    if user.can("billing.finance"):
        # Money actually collected today (payments), not invoices issued today
        context["today_revenue"] = Payment.objects.filter(paid_at__date=today).aggregate(s=Sum("amount"))["s"] or 0
        context["outstanding"] = open_qs.aggregate(s=Sum("remaining"))["s"] or 0
    return render(request, "dashboard/home.html", context)


@role_required("stats.view")
def statistics(request):
    period = parse_period(request.GET)
    return render(request, "dashboard/statistics.html", {
        **build_stats(period),
        "query": request.GET.urlencode(),
        "today": timezone.localdate(),
    })


@role_required("stats.view")
def statistics_excel(request):
    period = parse_period(request.GET)
    response = HttpResponse(
        stats_workbook(build_stats(period)),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="qutb-statistics-{period.filename_part}.xlsx"'
    return response
