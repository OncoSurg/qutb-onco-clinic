"""Financial report for a date range.

Two bases, labelled everywhere so they are never mixed up:
- collected: Payment rows by payment date (cash actually received)
- invoiced:  InvoiceItem totals by invoice date (what was billed)
"""
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal

from django.db.models import Count, DecimalField, F, Max, Min, Sum
from django.db.models.functions import TruncDate, TruncMonth
from django.utils import timezone

from followups.models import FollowUp
from oncoclinic_core.i18n import tr
from patients.models import Patient
from surgeries.models import Surgery
from .models import Expense, Invoice, InvoiceItem, Payment, Payout

MONEY = DecimalField(max_digits=14, decimal_places=2)
LINE_TOTAL = F("quantity") * F("unit_price")
ZERO = Decimal("0")
DAILY_LIMIT_DAYS = 62  # longer ranges are grouped by month

ARABIC_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
                 "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]


def month_name(month):
    """The month's name in the user's language (1 = January)."""
    return tr(ARABIC_MONTHS[month - 1])


@dataclass
class Period:
    kind: str      # day / month / year / all / range
    start: date
    end: date

    @property
    def label(self):
        if self.kind == "day":
            return tr("يوم {0}").format(f"{self.start:%Y-%m-%d}")
        if self.kind == "month":
            return tr("شهر {0} {1}").format(month_name(self.start.month), self.start.year)
        if self.kind == "year":
            return tr("سنة {0}").format(self.start.year)
        if self.kind == "all":
            return tr("كل الفترات (منذ {0})").format(f"{self.start:%Y-%m-%d}")
        return tr("من {0} إلى {1}").format(f"{self.start:%Y-%m-%d}", f"{self.end:%Y-%m-%d}")

    @property
    def filename_part(self):
        if self.kind == "month":
            return f"{self.start:%Y-%m}"
        if self.kind == "day":
            return f"{self.start:%Y-%m-%d}"
        if self.kind == "year":
            return f"{self.start.year}"
        if self.kind == "all":
            return "all"
        return f"{self.start:%Y-%m-%d}_{self.end:%Y-%m-%d}"


def parse_period(params):
    """?period=day&date=YYYY-MM-DD | ?period=month&month=YYYY-MM | ?period=year&year=YYYY | ?period=all
    | ?period=range&from=..&to=.. (default: this month)."""
    from followups.views import safe_date

    today = timezone.localdate()
    kind = params.get("period", "month")
    if kind == "day":
        day = safe_date(params.get("date")) or today
        return Period("day", day, day)
    if kind == "year":
        year = params.get("year", "")
        year = int(year) if year.isdigit() and 2000 <= int(year) <= 2100 else today.year
        return Period("year", date(year, 1, 1), date(year, 12, 31))
    if kind == "all":
        # Everything on record: from the oldest to the latest date of any kind (incl. scheduled ones)
        bounds = [
            Patient.objects.aggregate(a=Min("registered_on"), b=Max("registered_on")),
            Surgery.objects.aggregate(a=Min("date"), b=Max("date")),
            FollowUp.objects.aggregate(a=Min("scheduled_at"), b=Max("scheduled_at")),
            Invoice.objects.aggregate(a=Min("created_at"), b=Max("created_at")),
        ]
        dates = [timezone.localtime(v).date() if isinstance(v, datetime) else v
                 for row in bounds for v in row.values() if v]
        return Period("all", min(dates + [today]), max(dates + [today]))
    if kind == "range":
        start, end = safe_date(params.get("from")), safe_date(params.get("to"))
        if start and end:
            if start > end:
                start, end = end, start
            return Period("range", start, end)
        kind = "month"
    first = safe_date((params.get("month") or "") + "-01") or today.replace(day=1)
    return Period("month", first, first.replace(day=monthrange(first.year, first.month)[1]))


def build_report(period):
    rng = (period.start, period.end)

    payments = (Payment.objects.filter(paid_at__date__range=rng)
                .select_related("invoice__patient", "received_by").order_by("paid_at"))
    invoices = Invoice.objects.filter(created_at__date__range=rng)
    items = InvoiceItem.objects.filter(invoice__created_at__date__range=rng)

    collected = payments.aggregate(s=Sum("amount"))["s"] or ZERO
    invoiced = items.aggregate(s=Sum(LINE_TOTAL, output_field=MONEY))["s"] or ZERO

    by_method = [
        {"label": Invoice.PaymentMethod(row["method"]).label, "count": row["n"], "amount": row["total"]}
        for row in payments.order_by().values("method").annotate(n=Count("id"), total=Sum("amount")).order_by("-total")
    ]

    pass_through = InvoiceItem.PASS_THROUGH_TYPES
    by_type = []
    for row in (items.order_by().values("item_type")
                .annotate(n=Count("id"), total=Sum(LINE_TOTAL, output_field=MONEY)).order_by("-total")):
        by_type.append({
            "label": InvoiceItem.ItemType(row["item_type"]).label,
            "count": row["n"], "amount": row["total"],
            "pass_through": row["item_type"] in pass_through,
        })
    owed_total = sum((r["amount"] for r in by_type if r["pass_through"]), ZERO)

    payees = [
        {"type": InvoiceItem.ItemType(row["item_type"]).label, "payee": row["payee"] or "غير محدد",
         "count": row["n"], "amount": row["total"]}
        for row in (items.filter(item_type__in=pass_through).order_by()
                    .values("item_type", "payee")
                    .annotate(n=Count("id"), total=Sum(LINE_TOTAL, output_field=MONEY))
                    .order_by("item_type", "-total"))
    ]

    # Timeline: per day for short ranges, per month otherwise
    days = (period.end - period.start).days + 1
    monthly = days > DAILY_LIMIT_DAYS
    trunc = TruncMonth if monthly else TruncDate
    paid_by = {r["d"]: r["s"] for r in payments.order_by().annotate(d=trunc("paid_at")).values("d").annotate(s=Sum("amount"))}
    billed_by = {
        r["d"]: (r["s"], r["n"])
        for r in items.order_by().annotate(d=trunc("invoice__created_at")).values("d")
        .annotate(s=Sum(LINE_TOTAL, output_field=MONEY), n=Count("invoice", distinct=True))
    }
    timeline = []
    if monthly:
        keys = sorted(set(paid_by) | set(billed_by))
        for k in keys:
            label = f"{month_name(k.month)} {k.year}"
            billed, n = billed_by.get(k, (ZERO, 0))
            timeline.append({"label": label, "date": None, "invoices": n, "invoiced": billed,
                             "collected": paid_by.get(k, ZERO)})
    else:
        for i in range(days):
            d = period.start + timedelta(days=i)
            billed, n = billed_by.get(d, (ZERO, 0))
            timeline.append({"label": f"{d:%Y-%m-%d}", "date": d, "invoices": n, "invoiced": billed,
                             "collected": paid_by.get(d, ZERO)})

    surgeries = list(
        Surgery.objects.filter(date__date__range=rng).order_by().values("surgery_type__name")
        .annotate(n=Count("id")).order_by("-n")
    )

    from .views import with_totals  # local import: billing.views imports this module
    open_invoices = list(
        with_totals(Invoice.objects.exclude(payment_status=Invoice.PaymentStatus.PAID))
        .select_related("patient").order_by("created_at")
    )

    # Money going out in the period (by date paid): dues paid to others and clinic expenses
    expenses = Expense.objects.filter(date__range=rng)
    payouts = Payout.objects.filter(date__range=rng)
    expenses_total = expenses.aggregate(s=Sum("amount"))["s"] or ZERO
    payouts_total = payouts.aggregate(s=Sum("amount"))["s"] or ZERO
    expense_rows = [
        {"label": Expense.Category(r["category"]).label, "count": r["n"], "amount": r["total"]}
        for r in expenses.order_by().values("category").annotate(n=Count("id"), total=Sum("amount")).order_by("-total")
    ]
    payout_rows = [
        {"payee": r["payee"], "count": r["n"], "amount": r["total"]}
        for r in payouts.order_by().values("payee").annotate(n=Count("id"), total=Sum("amount")).order_by("-total")
    ]

    return {
        "period": period,
        "timeline_monthly": monthly,
        "expense_rows": expense_rows,
        "expenses": list(expenses.order_by("date", "id")),
        "payout_rows": payout_rows,
        "payouts": list(payouts.order_by("date", "id")),
        "summary": {
            "collected": collected,
            "payments_count": payments.count(),
            "invoiced": invoiced,
            "invoices_count": invoices.count(),
            "owed_to_others": owed_total,
            "clinic_net_invoiced": invoiced - owed_total,
            "outstanding_all": sum((i.remaining for i in open_invoices), ZERO),
            "new_patients": Patient.objects.filter(registered_on__range=rng).count(),
            "completed_visits": FollowUp.objects.filter(
                scheduled_at__date__range=rng, status=FollowUp.VisitStatus.COMPLETED).count(),
            "surgeries": sum(s["n"] for s in surgeries),
            "expenses": expenses_total,
            "payouts": payouts_total,
            # Cash basis: what came in minus what went out in the period
            "net_profit": collected - payouts_total - expenses_total,
        },
        "by_method": by_method,
        "by_type": by_type,
        "payees": payees,
        "timeline": timeline,
        "surgeries": surgeries,
        "payments": list(payments),
        "open_invoices": open_invoices,
    }
