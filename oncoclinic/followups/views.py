from datetime import datetime, time, timedelta

from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from accounts.permissions import role_required
from patients.models import Patient, VisitType
from surgeries.models import Surgery
from .forms import FollowUpForm, FollowUpPlanForm
from .plans import aware, plan_dates
from .models import FollowUp, default_doctor
from billing.visits import annotate_fees
from .reminders import reminder_message, whatsapp_url

Status = FollowUp.VisitStatus


def safe_date(value):
    try:
        return parse_date(value or "")
    except ValueError:
        return None


LATE_AFTER = timedelta(minutes=15)


def annotate_waiting(followups, now=None):
    """Set `waited_minutes` on each checked-in visit (minutes since check-in) and `is_late` on
    booked visits whose time passed by more than LATE_AFTER without the patient arriving."""
    now = now or timezone.now()
    for f in followups:
        f.waited_minutes = (
            int((now - f.checked_in_at).total_seconds() // 60)
            if f.status == Status.CHECKED_IN and f.checked_in_at else None
        )
        f.is_late = f.status == Status.SCHEDULED and f.scheduled_at < now - LATE_AFTER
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
        items = annotate_fees(annotate_waiting(list(base.filter(scheduled_at__date=day))))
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
            initial["visit_type"] = VisitType.REVISIT  # post-op follow-up
    day = safe_date(request.GET.get("date"))
    if day:
        initial["scheduled_at"] = timezone.make_aware(datetime.combine(day, time(9, 0)))
    doctor = default_doctor(request.user)  # the user if a doctor, else the clinic's doctor
    if doctor:
        initial["doctor"] = doctor.pk

    form = FollowUpForm(request.POST or None, initial=initial, clinical=request.user.can("followups.clinical"))
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            followup = form.save(commit=False)
            opened = ""
            if form.new_patient:
                followup.patient = Patient.objects.create(**form.new_patient, registered_by=request.user)
                followup.visit_type = VisitType.EXAM
                opened = f" · اتفتح ملف جديد رقم {followup.patient.file_number}"
            if followup.status == Status.CHECKED_IN:
                followup.checked_in_at = timezone.now()
            followup.save()
        local = timezone.localtime(followup.scheduled_at)
        messages.success(request, f"تم حجز موعد {followup.patient.full_name} يوم {local:%Y-%m-%d} "
                                  f"الساعة {local:%H:%M}{opened}")
        return redirect(reverse("followups:schedule") + f"?date={local:%Y-%m-%d}")
    return render(request, "followups/form.html", {"form": form})


@role_required("followups.book")
def followup_update(request, pk):
    followup = get_object_or_404(FollowUp.objects.select_related("patient"), pk=pk)
    previous_status, previous_time = followup.status, followup.scheduled_at
    form = FollowUpForm(request.POST or None, instance=followup, clinical=request.user.can("followups.clinical"))
    if request.method == "POST" and form.is_valid():
        followup = form.save(commit=False)
        if followup.status == Status.CHECKED_IN and previous_status != Status.CHECKED_IN:
            followup.checked_in_at = timezone.now()
        rescheduled = followup.reminder_sent and followup.scheduled_at != previous_time
        if rescheduled:
            # The patient was reminded of the old time: needs a new reminder
            followup.reminder_sent, followup.reminder_sent_at, followup.reminder_sent_by = False, None, None
        followup.save()
        messages.success(request, "تم حفظ الموعد" + (" · تغيّر الموعد، فأرسل للمريض تذكيرًا جديدًا" if rescheduled else ""))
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

    return redirect(_safe_next(request, "followups:schedule"))


def _safe_next(request, fallback):
    next_url = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        return reverse(fallback)
    return next_url


@role_required("followups.book")
def reminders(request):
    """Reminders to send for one day (default: tomorrow): scheduled visits, with a ready message."""
    today = timezone.localdate()
    day = safe_date(request.GET.get("date")) or today + timedelta(days=1)
    show = "all" if request.GET.get("show") == "all" else "pending"

    visits = (
        FollowUp.objects.filter(scheduled_at__date=day, status=Status.SCHEDULED)
        .select_related("patient", "doctor", "reminder_sent_by").order_by("scheduled_at")
    )
    rows = []
    for f in visits:
        message = reminder_message(f)
        rows.append({"f": f, "message": message, "whatsapp": whatsapp_url(f, message)})

    counts = {
        "total": len(rows),
        "sent": sum(1 for r in rows if r["f"].reminder_sent),
        "no_whatsapp": sum(1 for r in rows if not r["whatsapp"]),
    }
    counts["pending"] = counts["total"] - counts["sent"]
    if show == "pending":
        rows = [r for r in rows if not r["f"].reminder_sent]

    return render(request, "followups/reminders.html", {
        "rows": rows, "day": day, "today": today, "show": show, "counts": counts,
        "prev": day - timedelta(days=1), "next": day + timedelta(days=1),
    })


@role_required("followups.book")
@require_POST
def reminder_send(request, pk):
    """Record that the reminder was sent; for WhatsApp, continue to the prefilled chat."""
    followup = get_object_or_404(FollowUp.objects.select_related("patient", "doctor"), pk=pk)
    channel = request.POST.get("channel")

    if channel == "undo":
        followup.reminder_sent, followup.reminder_sent_at, followup.reminder_sent_by = False, None, None
        followup.save(update_fields=["reminder_sent", "reminder_sent_at", "reminder_sent_by"])
        messages.info(request, f"أُلغيت علامة التذكير لـ {followup.patient.full_name}")
        return redirect(_safe_next(request, "followups:reminders"))

    followup.reminder_sent, followup.reminder_sent_at, followup.reminder_sent_by = True, timezone.now(), request.user
    followup.save(update_fields=["reminder_sent", "reminder_sent_at", "reminder_sent_by"])

    if channel == "whatsapp":
        url = whatsapp_url(followup)
        if url:
            return redirect(url)
    messages.success(request, f"تم تسجيل إرسال التذكير لـ {followup.patient.full_name}")
    return redirect(_safe_next(request, "followups:reminders"))


@role_required("surgeries.edit")
def plan(request, surgery_pk):
    """Book a post-operative follow-up plan: preview the dates, then create the appointments."""
    surgery = get_object_or_404(Surgery.objects.select_related("patient", "surgery_type", "lead_surgeon"),
                                pk=surgery_pk)
    initial = {"doctor": surgery.lead_surgeon_id}
    form = FollowUpPlanForm(request.POST or None, initial=initial)
    surgery_day = timezone.localtime(surgery.date).date()
    taken = {
        timezone.localtime(dt).date()
        for dt in FollowUp.objects.filter(patient=surgery.patient).values_list("scheduled_at", flat=True)
    }

    def preview(protocol, every, count, wound_check):
        return [{"date": day, "label": label, "exists": day in taken}
                for day, label in plan_dates(surgery_day, protocol, every, count, wound_check)]

    visits, created = [], 0
    if request.method == "GET":  # show the default protocol straight away
        visits = preview(form.fields["protocol"].initial, None, None, form.fields["wound_check"].initial)
    elif form.is_valid():
        d = form.cleaned_data
        visits = preview(d["protocol"], d["every"], d["count"], d["wound_check"])
        if request.POST.get("action") == "create":
            for v in visits:
                if v["exists"]:
                    continue
                FollowUp.objects.create(
                    patient=surgery.patient, doctor=d["doctor"], related_surgery=surgery,
                    scheduled_at=aware(v["date"], d["at"]), status=Status.SCHEDULED,
                    visit_type=VisitType.REVISIT,
                    visit_notes=f"{v['label']} ({surgery.surgery_type.name})",
                    requested_tests="" if v["label"] == "متابعة الجرح" else d["tests"],
                )
                created += 1
            messages.success(request, f"تم حجز {created} موعد متابعة للمريض {surgery.patient.full_name}"
                             + (f" · تم تخطي {len(visits) - created} يوم محجوز من قبل" if created < len(visits) else ""))
            return redirect("surgeries:detail", pk=surgery.pk)
    return render(request, "followups/plan.html", {"surgery": surgery, "form": form, "visits": visits})
