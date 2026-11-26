"""Clinic statistics for a period: patients, surgeries, diagnosis, area, referring doctors, rates.

Aggregates only (no patient names), so doctors can see them without opening patient files.
Patients are counted by the date their file was opened (registered_on, may be backdated), surgeries by surgery date, visits by appointment date.
"""
from collections import Counter
from datetime import datetime, timedelta

from django.db.models import Count, Min
from django.db.models.functions import TruncDate, TruncDay, TruncMonth
from django.utils import timezone

from billing.reports import ARABIC_MONTHS, DAILY_LIMIT_DAYS
from followups.models import FollowUp
from patients.models import Patient
from surgeries.models import Surgery

EMPTY = "غير محدد"
TOP = 15  # longer lists fold the rest into "أخرى"
AGE_GROUPS = [(0, 29, "أقل من 30"), (30, 44, "30 – 44"), (45, 59, "45 – 59"), (60, 74, "60 – 74"), (75, 200, "75 فأكثر")]
Visit = FollowUp.VisitStatus


def bars(pairs, top=TOP):
    """[(label, count)] -> rows with percentage of the total and bar width relative to the largest.
    «غير محدد» (empty) always comes last and doesn't set the scale, so a big blank count doesn't
    flatten the real bars (its own bar is capped at full width)."""
    merged = Counter()
    for label, count in pairs:
        merged[(label or "").strip() or EMPTY] += count
    blank = merged.pop(EMPTY, 0)
    items = merged.most_common()
    if top and len(items) > top:
        items = items[:top] + [("أخرى", sum(n for _, n in items[top:]))]
    if blank:
        items.append((EMPTY, blank))
    total = sum(n for _, n in items)
    peak = max((n for label, n in items if label != EMPTY), default=0) or blank
    return [
        {"label": label, "count": n,
         "pct": round(100 * n / total) if total else 0,
         "width": min(100, round(100 * n / peak, 1)) if peak else 0}
        for label, n in items
    ]


def grouped(queryset, field, top=TOP):
    rows = queryset.order_by().values(field).annotate(n=Count("pk"))
    return bars(((r[field], r["n"]) for r in rows), top=top)


def timeline(queryset, date_field, period):
    """Counts per day (short periods) or per month, including empty slots, in date order."""
    monthly = (period.end - period.start).days + 1 > DAILY_LIMIT_DAYS
    trunc = TruncMonth if monthly else TruncDay  # both work on DateField and DateTimeField
    counts = {}
    for row in queryset.order_by().annotate(slot=trunc(date_field)).values("slot").annotate(n=Count("pk")):
        slot = row["slot"]
        if isinstance(slot, datetime):  # DateTimeField: local midnight
            slot = slot.date()
        key = (slot.year, slot.month) if monthly else slot
        counts[key] = counts.get(key, 0) + row["n"]

    slots = []
    if monthly:
        y, m = period.start.year, period.start.month
        while (y, m) <= (period.end.year, period.end.month):
            slots.append(((y, m), f"{ARABIC_MONTHS[m - 1]} {y}"))
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    else:
        d = period.start
        while d <= period.end:
            slots.append((d, f"{d:%Y-%m-%d}"))
            d += timedelta(days=1)
    peak = max(counts.values(), default=0)
    return monthly, [
        {"label": label, "count": counts.get(key, 0),
         "width": round(100 * counts.get(key, 0) / peak, 1) if peak else 0}
        for key, label in slots
    ]


def months_in(period):
    return (period.end.year - period.start.year) * 12 + period.end.month - period.start.month + 1


def pct(part, whole):
    return round(100 * part / whole) if whole else None


def build_stats(period):
    rng = (period.start, period.end)
    today = timezone.localdate()
    patients = Patient.objects.filter(registered_on__range=rng)
    surgeries = Surgery.objects.filter(date__date__range=rng)
    visits = FollowUp.objects.filter(scheduled_at__date__range=rng)
    new_count = patients.count()
    surgery_count = surgeries.count()
    months = months_in(period)

    # --- patients -------------------------------------------------------------------------
    ages = Counter()
    for born in patients.values_list("birth_date", flat=True):
        if born is None:  # age not entered
            ages[EMPTY] += 1
            continue
        age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
        ages[next(label for lo, hi, label in AGE_GROUPS if lo <= age <= hi)] += 1
    order = [g[2] for g in AGE_GROUPS] + [EMPTY]
    age_rows = bars(((label, ages.get(label, 0)) for label in order if label != EMPTY or ages.get(EMPTY)), top=None)
    age_rows.sort(key=lambda r: order.index(r["label"]))  # keep age order

    gender_labels = dict(Patient.Gender.choices)
    status_labels = dict(Patient.Status.choices)
    patients_monthly, patients_trend = timeline(patients, "registered_on", period)

    # --- surgeries ------------------------------------------------------------------------
    service_labels = dict(Surgery.ServiceType.choices)
    # the result is free text now: count recorded / with complications / not recorded yet
    recorded = surgeries.exclude(outcome="")
    outcome_pairs = [
        ("سُجّلت النتيجة", recorded.filter(complications="").count()),
        ("سُجّلت النتيجة · حدثت مضاعفات", recorded.exclude(complications="").count()),
        ("مجدولة / لم تُسجَّل النتيجة", surgeries.filter(outcome="").count()),
    ]
    outcome_pairs = [pair for pair in outcome_pairs if pair[1]]
    # lead_surgeon may be empty (not chosen, or the account was deleted): all three come back None
    surgeon_pairs = [
        (f'{r["lead_surgeon__first_name"] or ""} {r["lead_surgeon__last_name"] or ""}'.strip()
         or r["lead_surgeon__username"] or EMPTY, r["n"])
        for r in surgeries.order_by().values(
            "lead_surgeon__first_name", "lead_surgeon__last_name", "lead_surgeon__username").annotate(n=Count("pk"))
    ]
    surgeries_monthly, surgeries_trend = timeline(surgeries, "date", period)

    # --- referring doctors: patients and how many of them had surgery ------------------------
    # "Operated" = a surgery that has already taken place (scheduled future ones don't count yet)
    done_surgeries = Surgery.objects.filter(date__lte=timezone.now())
    operated_ids = set(done_surgeries.values_list("patient_id", flat=True))
    referrals = {}
    for pid, doctor in patients.values_list("id", "referring_doctor"):
        key = (doctor or "").strip() or EMPTY
        row = referrals.setdefault(key, {"label": key, "count": 0, "operated": 0})
        row["count"] += 1
        row["operated"] += pid in operated_ids
    # named doctors first, «غير محدد» last and not setting the scale (as in bars())
    referral_rows = sorted(referrals.values(), key=lambda r: (r["label"] == EMPTY, -r["count"], r["label"]))
    peak = max((r["count"] for r in referral_rows if r["label"] != EMPTY), default=0) or max(
        (r["count"] for r in referral_rows), default=0)
    for r in referral_rows:
        r["width"] = min(100, round(100 * r["count"] / peak, 1)) if peak else 0
        r["pct"] = pct(r["count"], new_count)
        r["operated_pct"] = pct(r["operated"], r["count"])

    # --- rates ------------------------------------------------------------------------------
    by_status = dict(visits.order_by().values_list("status").annotate(n=Count("pk")))
    held = by_status.get(Visit.COMPLETED, 0)
    no_show = by_status.get(Visit.NO_SHOW, 0)
    cancelled = by_status.get(Visit.CANCELLED, 0)
    working_days = (visits.filter(status=Visit.COMPLETED).order_by()
                    .annotate(d=TruncDate("scheduled_at")).values("d").distinct().count())
    new_operated = sum(1 for pid in patients.values_list("id", flat=True) if pid in operated_ids)

    first_surgery = dict(done_surgeries.order_by().values_list("patient_id").annotate(first=Min("date")))
    waits = [
        (timezone.localtime(first_surgery[pid]).date() - opened).days
        for pid, opened in patients.values_list("id", "registered_on")
        if pid in first_surgery and timezone.localtime(first_surgery[pid]).date() >= opened
    ]

    rates = {
        "visits_total": sum(n for s, n in by_status.items() if s != Visit.CANCELLED),
        "visits_held": held,
        "working_days": working_days,
        "visits_per_day": round(held / working_days, 1) if working_days else None,
        "attendance_pct": pct(held, held + no_show),
        "no_show_pct": pct(no_show, held + no_show),
        "cancelled_pct": pct(cancelled, sum(by_status.values())),
        "new_per_month": round(new_count / months, 1),
        "surgeries_per_month": round(surgery_count / months, 1),
        "surgery_conversion_pct": pct(new_operated, new_count),
        "new_operated": new_operated,
        "days_to_surgery": round(sorted(waits)[len(waits) // 2]) if waits else None,  # median
    }

    return {
        "period": period,
        "summary": {
            "patients_total": Patient.objects.count(),
            "patients_new": new_count,
            "surgeries": surgery_count,
            "visits_held": held,
        },
        "patients": {
            "by_gender": bars((gender_labels.get(r["gender"], r["gender"]), r["n"])
                              for r in patients.order_by().values("gender").annotate(n=Count("pk"))),
            "by_age": age_rows,
            "by_status": bars((status_labels.get(r["current_status"], r["current_status"]), r["n"])
                              for r in patients.order_by().values("current_status").annotate(n=Count("pk"))),
            "trend_monthly": patients_monthly,
            "trend": patients_trend,
        },
        "surgeries": {
            "by_type": grouped(surgeries, "surgery_type__name"),
            "by_surgeon": bars(surgeon_pairs),
            "by_outcome": bars(outcome_pairs, top=None),
            "by_hospital": grouped(surgeries, "hospital"),
            "by_service": bars(((service_labels.get(r["service_type"], r["service_type"]), r["n"])
                                for r in surgeries.order_by().values("service_type").annotate(n=Count("pk"))), top=None),
            "trend_monthly": surgeries_monthly,
            "trend": surgeries_trend,
        },
        "diagnosis": grouped(patients, "tumor_type"),
        "tumor_location": grouped(patients, "tumor_location"),
        "areas": grouped(patients, "area"),
        "referrals": referral_rows,
        "rates": rates,
    }
