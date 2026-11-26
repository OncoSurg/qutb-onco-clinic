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


VIEWS = [("day", "اليوم"), ("week", "الأسبوع"), ("month", "الشهر")]
# who is with the doctor and who waits come first (waiting in arrival order), then late and booked
# by time, then done, then no-show / cancelled
ORDER = {Status.IN_CONSULTATION: 0, Status.CHECKED_IN: 1, Status.SCHEDULED: 2, Status.COMPLETED: 3,
         Status.NO_SHOW: 4, Status.CANCELLED: 5}


def _rank(f):
    arrived = f.status == Status.CHECKED_IN and f.checked_in_at
    return ORDER.get(f.status, 9), (f.checked_in_at if arrived else f.scheduled_at)


def week_start(day):
    return day - timedelta(days=(day.weekday() + 2) % 7)  # the clinic week starts on Saturday


@login_required
def home(request):
    """The clinic's one page: today (or any day) with each patient's state, the week, or the month,
    chosen at the top; today also shows tomorrow's reminders, upcoming surgeries and the money."""
    from followups.views import safe_date
    user = request.user
    today = timezone.localdate()
    now = timezone.now()
    schedule = user.can("followups.view")
    view = request.GET.get("view", "day")
    view = view if view in dict(VIEWS) and schedule else "day"
    day = (safe_date(request.GET.get("date")) if schedule else None) or today
    base = FollowUp.objects.select_related("patient", "doctor").order_by("scheduled_at")
    context = {"today": today, "day": day, "view": view, "views": VIEWS, "status_choices": Status.choices,
               "open_invoices": None}

    if view == "week":
        start = week_start(day)
        by_day = {start + timedelta(days=i): [] for i in range(7)}
        for f in base.filter(scheduled_at__date__range=(start, start + timedelta(days=6))):
            by_day.setdefault(timezone.localtime(f.scheduled_at).date(), []).append(f)
        context.update(week=sorted(by_day.items()), start=start, end=start + timedelta(days=6),
                       prev=start - timedelta(days=7), next=start + timedelta(days=7))
    elif view == "month":
        context.update(_month(day, today))
    else:
        followups = annotate_fees(annotate_waiting(list(base.filter(scheduled_at__date=day)), now))
        followups.sort(key=_rank)
        context.update(
            todays_followups=followups, prev=day - timedelta(days=1), next=day + timedelta(days=1),
            waiting_count=sum(1 for f in followups if f.status == Status.CHECKED_IN),
            booked_count=sum(1 for f in followups if f.status not in (Status.CANCELLED, Status.NO_SHOW)),
            completed_count=sum(1 for f in followups if f.status == Status.COMPLETED),
            new_patients_count=Patient.objects.filter(registered_on=day).count(),
        )

    if view == "day" and day == today and user.can("followups.book"):
        from followups.views import past_open_visits
        stale = past_open_visits()
        context["past_open_count"] = stale.count()
        oldest = stale.order_by("scheduled_at").values_list("scheduled_at", flat=True).first()
        context["past_open_oldest"] = timezone.localtime(oldest).date() if oldest else None

    if view == "day" and day == today:
        # Side boxes and the open-invoices table show only when they have something in them,
        # so on a normal day the patient list gets the whole width.
        if user.can("surgeries.view"):
            context["upcoming_surgeries"] = list(
                Surgery.objects.filter(date__gte=now)
                .select_related("patient", "surgery_type", "lead_surgeon").order_by("date")[:10])
        if user.can("followups.book"):
            tomorrow = FollowUp.objects.filter(scheduled_at__date=today + timedelta(days=1), status=Status.SCHEDULED)
            context["reminders_total"] = tomorrow.count()
            context["reminders_pending"] = tomorrow.filter(reminder_sent=False).count()
        context["show_side"] = bool(context.get("upcoming_surgeries") or context.get("reminders_total"))
        if user.can("billing.view"):
            open_qs = with_totals(Invoice.objects.exclude(payment_status=Invoice.PaymentStatus.PAID))
            context["open_invoices"] = list(open_qs.select_related("patient").order_by("-created_at")[:10])
        if user.can("billing.finance"):
            # money actually collected today (payments), not invoices issued today
            context["today_revenue"] = Payment.objects.filter(paid_at__date=today).aggregate(s=Sum("amount"))["s"] or 0
            context["outstanding"] = open_qs.aggregate(s=Sum("remaining"))["s"] or 0
    return render(request, "dashboard/home.html", context)


def _month(day, today):
    """Calendar of the month (weeks Saturday to Friday): appointments and surgeries per day."""
    first = day.replace(day=1)
    next_month = (first + timedelta(days=32)).replace(day=1)
    start = week_start(first)
    end = week_start(next_month - timedelta(days=1)) + timedelta(days=6)
    booked, done, surgeries = {}, {}, {}
    rows = (FollowUp.objects.filter(scheduled_at__date__range=(start, end)).exclude(status=Status.CANCELLED)
            .values_list("scheduled_at", "status"))
    for when, status in rows:
        d = timezone.localtime(when).date()
        booked[d] = booked.get(d, 0) + 1
        done[d] = done.get(d, 0) + (status == Status.COMPLETED)
    for when in Surgery.objects.filter(date__date__range=(start, end)).values_list("date", flat=True):
        d = timezone.localtime(when).date()
        surgeries[d] = surgeries.get(d, 0) + 1
    weeks, d = [], start
    while d <= end:
        weeks.append([{"date": d + timedelta(days=i), "in_month": (d + timedelta(days=i)).month == first.month,
                       "booked": booked.get(d + timedelta(days=i), 0), "done": done.get(d + timedelta(days=i), 0),
                       "surgeries": surgeries.get(d + timedelta(days=i), 0)} for i in range(7)])
        d += timedelta(days=7)
    return {"weeks": weeks, "month_first": first, "weekdays": [w["date"] for w in weeks[0]],
            "prev": (first - timedelta(days=1)).replace(day=1), "next": next_month,
            "month_total": sum(v for k, v in booked.items() if k.month == first.month)}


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
