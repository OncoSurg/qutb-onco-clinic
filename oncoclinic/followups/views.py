from datetime import datetime, time, timedelta

from django.contrib import messages
from accounts.permissions import role_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from patients.models import Patient
from surgeries.models import Surgery
from .forms import FollowUpForm
from .models import FollowUp

Status = FollowUp.VisitStatus


def safe_date(value):
    try:
        return parse_date(value or "")
    except ValueError:
        return None


def annotate_waiting(followups, now=None):
    """Set `waited_minutes` on each checked-in visit (minutes since check-in)."""
    now = now or timezone.now()
    for f in followups:
        f.waited_minutes = (
            int((now - f.checked_in_at).total_seconds() // 60)
            if f.status == Status.CHECKED_IN and f.checked_in_at else None
        )
    return followups


@role_required("followups.view")
def schedule(request):
    """Appointment schedule, day or week view (the week starts on Saturday)."""
    view = "week" if request.GET.get("view") == "week" else "day"
    day = safe_date(request.GET.get("date")) or timezone.localdate()
    base = FollowUp.objects.select_related("patient", "doctor").order_by("scheduled_at")

    ctx = {"view": view, "day": day, "today": timezone.localdate(), "status_choices": Status.choices}

    if view == "week":
        start = day - timedelta(days=(day.weekday() + 2) % 7)
        end = start + timedelta(days=6)
        items = base.filter(scheduled_at__date__range=(start, end))
        by_day = {start + timedelta(days=i): [] for i in range(7)}
        for f in items:
            by_day.setdefault(timezone.localtime(f.scheduled_at).date(), []).append(f)
        ctx.update(
            week=sorted(by_day.items()), start=start, end=end,
            prev=start - timedelta(days=7), next=start + timedelta(days=7),
        )
    else:
        items = annotate_waiting(list(base.filter(scheduled_at__date=day)))
        ctx.update(
            items=items,
            prev=day - timedelta(days=1), next=day + timedelta(days=1),
            counts={
                "total": sum(1 for f in items if f.status not in (Status.CANCELLED, Status.NO_SHOW)),
                "waiting": sum(1 for f in items if f.status == Status.CHECKED_IN),
                "with_doctor": sum(1 for f in items if f.status == Status.IN_CONSULTATION),
                "completed": sum(1 for f in items if f.status == Status.COMPLETED),
                "no_show": sum(1 for f in items if f.status == Status.NO_SHOW),
            },
        )
    return render(request, "followups/schedule.html", ctx)


@role_required("followups.book")
def followup_create(request):
    initial = {}
    patient_id = request.GET.get("patient")
    if patient_id and patient_id.isdigit() and Patient.objects.filter(pk=patient_id).exists():
        initial["patient"] = patient_id
        surgery_id = request.GET.get("surgery", "")
        if surgery_id.isdigit() and Surgery.objects.filter(pk=surgery_id, patient_id=patient_id).exists():
            initial["related_surgery"] = surgery_id
    day = safe_date(request.GET.get("date"))
    if day:
        initial["scheduled_at"] = timezone.make_aware(datetime.combine(day, time(9, 0)))
    if request.user.is_doctor():
        initial["doctor"] = request.user.pk

    form = FollowUpForm(request.POST or None, initial=initial, clinical=request.user.can("followups.clinical"))
    if request.method == "POST" and form.is_valid():
        followup = form.save(commit=False)
        if followup.status == Status.CHECKED_IN:
            followup.checked_in_at = timezone.now()
        followup.save()
        local = timezone.localtime(followup.scheduled_at)
        messages.success(request, f"تم حجز موعد {followup.patient.full_name} يوم {local:%Y-%m-%d} الساعة {local:%H:%M}")
        return redirect(reverse("followups:schedule") + f"?date={local:%Y-%m-%d}")
    return render(request, "followups/form.html", {"form": form})


@role_required("followups.book")
def followup_update(request, pk):
    followup = get_object_or_404(FollowUp.objects.select_related("patient"), pk=pk)
    previous_status = followup.status
    form = FollowUpForm(request.POST or None, instance=followup, clinical=request.user.can("followups.clinical"))
    if request.method == "POST" and form.is_valid():
        followup = form.save(commit=False)
        if followup.status == Status.CHECKED_IN and previous_status != Status.CHECKED_IN:
            followup.checked_in_at = timezone.now()
        followup.save()
        messages.success(request, "تم حفظ الموعد")
        return redirect("patients:detail", pk=followup.patient_id)
    return render(request, "followups/form.html", {"form": form, "followup": followup})


@role_required("followups.book")
@require_POST
def set_status(request, pk):
    """Quick status change from the day schedule or the dashboard."""
    followup = get_object_or_404(FollowUp, pk=pk)
    new_status = request.POST.get("status")
    if new_status in Status.values and new_status != followup.status:
        followup.status = new_status
        fields = ["status"]
        if new_status == Status.CHECKED_IN:
            followup.checked_in_at = timezone.now()
            fields.append("checked_in_at")
        followup.save(update_fields=fields)
        messages.success(request, f"{followup.patient.full_name}: {followup.get_status_display()}")

    next_url = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        next_url = "followups:schedule"
    return redirect(next_url)
