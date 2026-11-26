from decimal import Decimal
from urllib.parse import urlencode

from django.contrib import messages
from accounts.permissions import role_required
from oncoclinic_core.i18n import tr
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from followups.models import FollowUp
from patients.models import Patient, file_number_search
from surgeries.models import Surgery
from django.http import HttpResponse

from .excel import report_workbook
from .forms import (ExpenseForm, InvoiceForm, PaymentForm, PayoutForm, item_formset,
                    require_priced_rows, suggested_items)
from .ledger import payee_balances
from .models import Expense, Invoice, Payment, Payout
from .reports import build_report, parse_period

# "all" first and by default: paid visit fees must show when the page opens
STATUS_FILTERS = [("all", "الكل"), ("open", "عليها مستحقات"), ("PAID", "مدفوعة بالكامل")]
MONEY = DecimalField(max_digits=14, decimal_places=2)


def with_totals(invoices):
    return invoices.annotate(
        total=Coalesce(Sum(F("items__quantity") * F("items__unit_price"), output_field=MONEY), Decimal("0"),
                       output_field=MONEY)
    ).annotate(remaining=ExpressionWrapper(F("total") - F("amount_paid"), output_field=MONEY))


def can_see_finance(user):
    return user.can("billing.finance")


@role_required("billing.view")
def invoice_list(request):
    status = request.GET.get("status", "all")
    if status not in dict(STATUS_FILTERS):
        status = "all"
    q = request.GET.get("q", "").strip()

    invoices = with_totals(Invoice.objects.select_related("patient", "related_surgery__surgery_type",
                                                          "related_followup"))
    if status == "open":
        invoices = invoices.exclude(payment_status=Invoice.PaymentStatus.PAID)
    elif status == "PAID":
        invoices = invoices.filter(payment_status=Invoice.PaymentStatus.PAID)
    if q:
        invoices = invoices.filter(
            Q(invoice_number__icontains=q) | Q(patient__full_name__icontains=q)
            | file_number_search(q, prefix="patient__") | Q(patient__phone__icontains=q)
        )
    invoices = invoices.order_by("-created_at")

    page = Paginator(invoices, 25).get_page(request.GET.get("page"))
    rows = list(page)
    open_count = Invoice.objects.exclude(payment_status=Invoice.PaymentStatus.PAID).count()
    context = {
        "page": page,
        # paid / remaining columns only when a bill on this page isn't fully paid (else they repeat the total)
        "show_partial": any(inv.remaining for inv in rows),
        # the status tabs only while some bill is still open (or one is chosen)
        "show_tabs": bool(open_count) or status != "all",
        "open_count": open_count,
        "status": status,
        "statuses": STATUS_FILTERS,
        "q": q,
        "filters": urlencode({k: v for k, v in {"status": status, "q": q}.items() if v}),
        "show_finance": can_see_finance(request.user),
    }
    if context["show_finance"]:
        today = timezone.localdate()
        open_invoices = with_totals(Invoice.objects.exclude(payment_status=Invoice.PaymentStatus.PAID))
        context.update(
            collected_today=Payment.objects.filter(paid_at__date=today).aggregate(s=Sum("amount"))["s"] or 0,
            collected_month=Payment.objects.filter(
                paid_at__year=today.year, paid_at__month=today.month).aggregate(s=Sum("amount"))["s"] or 0,
            outstanding=open_invoices.aggregate(s=Sum("remaining"))["s"] or 0,
        )
    return render(request, "billing/list.html", context)


def _source(request):
    """The patient / surgery / visit a new invoice is created from (?patient= / ?surgery= / ?followup=)."""
    surgery = followup = None
    sid, fid, pid = (request.GET.get(k, "") for k in ("surgery", "followup", "patient"))
    if sid.isdigit():
        surgery = Surgery.objects.select_related("surgery_type", "patient").filter(pk=sid).first()
    if fid.isdigit():
        followup = FollowUp.objects.select_related("patient").filter(pk=fid).first()
    patient = (surgery and surgery.patient) or (followup and followup.patient)
    if not patient and pid.isdigit():
        patient = Patient.objects.filter(pk=pid).first()
    return patient, surgery, followup


@role_required("billing.create")
def invoice_create(request):
    patient, surgery, followup = _source(request)
    if followup:
        # a visit's fee is charged once («تحصيل الكشف»): never a second consultation invoice
        from .visits import visit_invoice
        existing = visit_invoice(followup)
        if existing:
            messages.info(request, tr("الزيارة دي ليها فاتورة كشف بالفعل: {0}").format(existing.invoice_number))
            return redirect("billing:detail", pk=existing.pk)
    initial = {"patient": patient and patient.pk,
               "related_surgery": surgery and surgery.pk,
               "related_followup": followup and followup.pk}
    rows = suggested_items(surgery, followup)
    FormSet = item_formset(extra=len(rows) + 2)

    form = InvoiceForm(request.POST or None, initial=initial)
    formset = require_priced_rows(FormSet(request.POST or None, instance=Invoice(), initial=rows, prefix="items"))

    if request.method == "POST" and form.is_valid() and formset.is_valid():
        with transaction.atomic():
            invoice = form.save(commit=False)
            invoice.issued_by = request.user
            invoice.save()
            formset.instance = invoice
            formset.save()
            invoice.refresh_payment_totals()
        messages.success(request, tr("تم إصدار الفاتورة {0} للمريض {1}").format(invoice.invoice_number, invoice.patient.full_name))
        return redirect("billing:detail", pk=invoice.pk)

    return render(request, "billing/form.html", {"form": form, "formset": formset, "surgery": surgery})


@role_required("billing.edit")
def invoice_update(request, pk):
    invoice = get_object_or_404(Invoice.objects.select_related("patient"), pk=pk)
    FormSet = item_formset(extra=2)
    form = InvoiceForm(request.POST or None, instance=invoice)
    formset = FormSet(request.POST or None, instance=invoice, prefix="items")

    if request.method == "POST" and form.is_valid() and formset.is_valid():
        with transaction.atomic():
            form.save()
            formset.save()
            invoice.refresh_payment_totals()
        if invoice.amount_paid > invoice.total_amount:
            messages.warning(request, "تنبيه: المدفوع أصبح أكبر من إجمالي الفاتورة بعد التعديل.")
        messages.success(request, "تم حفظ الفاتورة")
        return redirect("billing:detail", pk=invoice.pk)

    return render(request, "billing/form.html", {"form": form, "formset": formset, "invoice": invoice})


@role_required("billing.view")
def invoice_detail(request, pk):
    invoice = get_object_or_404(
        Invoice.objects.select_related("patient", "related_surgery__surgery_type", "related_followup", "issued_by"),
        pk=pk,
    )
    breakdown, clinic_net = invoice.payee_breakdown()
    return render(request, "billing/detail.html", {
        "invoice": invoice,
        "items": invoice.items.all(),
        "payments": invoice.payments.select_related("received_by"),
        "payment_form": PaymentForm(initial={"method": invoice.payment_method, "amount": invoice.remaining_amount}),
        "breakdown": breakdown,
        "clinic_net": clinic_net,
        "show_finance": can_see_finance(request.user),
    })


@role_required("billing.create")
@require_POST
def visit_charge(request, pk):
    """«تحصيل الكشف» on a visit row: invoice the visit at the price-list fee and record it as paid in cash."""
    from .visits import charge_visit, visit_prices
    visit = get_object_or_404(FollowUp.objects.select_related("patient"), pk=pk)
    invoice = charge_visit(visit, visit_prices()[visit.visit_type], request.user)
    if invoice:
        messages.success(request, tr("تم تحصيل {0} {1} ج.م من {2} · فاتورة {3}").format(
            tr(visit.get_visit_type_display()), f"{invoice.total_amount:,.0f}", visit.patient.full_name, invoice.invoice_number))
    else:
        messages.error(request, "الزيارة دي اتحصّلت قبل كده، أو سعر الكشف مش متسجّل (الإدارة ← أسعار الكشوفات).")
    from django.utils.http import url_has_allowed_host_and_scheme
    back = request.POST.get("next", "")
    ok = url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()})
    return redirect(back if ok else reverse("dashboard-home"))


@role_required("billing.create")
@require_POST
def payment_add(request, pk):
    invoice = get_object_or_404(Invoice, pk=pk)
    form = PaymentForm(request.POST, remaining=invoice.remaining_amount)
    if form.is_valid():
        with transaction.atomic():
            payment = form.save(commit=False)
            payment.invoice = invoice
            payment.received_by = request.user
            payment.save()
            invoice.refresh_payment_totals()
        messages.success(request, tr("تم تسجيل دفعة {0} ج.م · المتبقي {1} ج.م").format(f"{payment.amount:,.2f}", f"{invoice.remaining_amount:,.2f}"))
    else:
        messages.error(request, " ".join(tr(e) for errs in form.errors.values() for e in errs))
    return redirect(reverse("billing:detail", args=[invoice.pk]) + "#payments")


@role_required("billing.finance")
def financial_report(request):
    period = parse_period(request.GET)
    report = build_report(period)
    return render(request, "billing/report.html", {
        **report,
        "query": request.GET.urlencode(),
        "today": timezone.localdate(),
    })


@role_required("billing.finance")
def financial_report_excel(request):
    period = parse_period(request.GET)
    content = report_workbook(build_report(period))
    response = HttpResponse(
        content, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = f'attachment; filename="qutb-financial-report-{period.filename_part}.xlsx"'
    return response


# --- Accounts: expenses and dues to others (admin / accountant) ---------------------------------

@role_required("billing.finance")
def expense_list(request):
    period = parse_period(request.GET)
    category = request.GET.get("category", "")
    expenses = Expense.objects.filter(date__range=(period.start, period.end)).select_related("recorded_by")
    if category in Expense.Category.values:
        expenses = expenses.filter(category=category)
    by_category = [
        {"label": Expense.Category(r["category"]).label, "total": r["total"], "n": r["n"]}
        for r in Expense.objects.filter(date__range=(period.start, period.end)).order_by()
        .values("category").annotate(total=Sum("amount"), n=Count("id")).order_by("-total")
    ]
    return render(request, "billing/expenses.html", {
        "period": period, "expenses": expenses, "category": category,
        "categories": Expense.Category.choices, "by_category": by_category,
        "total": expenses.aggregate(s=Sum("amount"))["s"] or 0,
        "query": request.GET.urlencode(), "today": timezone.localdate(),
    })


@role_required("billing.finance")
def expense_edit(request, pk=None):
    expense = get_object_or_404(Expense, pk=pk) if pk else None
    form = ExpenseForm(request.POST or None, instance=expense)
    if request.method == "POST" and form.is_valid():
        expense = form.save(commit=False)
        if not expense.pk:
            expense.recorded_by = request.user
        expense.save()
        messages.success(request, tr("تم حفظ المصروف: {0} ({1} ج.م)").format(expense.description, f"{expense.amount:,.2f}"))
        return redirect(reverse("billing:expenses") + f"?period=month&month={expense.date:%Y-%m}")
    return render(request, "billing/expense_form.html", {"form": form, "expense": expense})


@role_required("billing.finance")
@require_POST
def expense_delete(request, pk):
    expense = get_object_or_404(Expense, pk=pk)
    month = f"{expense.date:%Y-%m}"
    expense.delete()
    messages.success(request, "تم حذف المصروف")
    return redirect(reverse("billing:expenses") + f"?period=month&month={month}")


@role_required("billing.finance")
def payees(request):
    period = parse_period(request.GET)
    payouts = Payout.objects.filter(date__range=(period.start, period.end)).select_related("recorded_by")
    balances = payee_balances()
    return render(request, "billing/payees.html", {
        "balances": balances,
        "totals": {k: sum((b[k] for b in balances), Decimal("0")) for k in ("due", "paid", "remaining")},
        "payouts": payouts, "period": period,
        "payouts_total": payouts.aggregate(s=Sum("amount"))["s"] or 0,
        "query": request.GET.urlencode(), "today": timezone.localdate(),
    })


@role_required("billing.finance")
def payout_create(request):
    initial = {k: request.GET[k] for k in ("payee", "item_type", "amount") if request.GET.get(k)}
    form = PayoutForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        payout = form.save(commit=False)
        payout.recorded_by = request.user
        payout.save()
        messages.success(request, tr("تم تسجيل دفع {0} ج.م إلى {1}").format(f"{payout.amount:,.2f}", payout.payee))
        return redirect("billing:payees")
    return render(request, "billing/payout_form.html", {"form": form})


@role_required("billing.finance")
@require_POST
def payout_delete(request, pk):
    get_object_or_404(Payout, pk=pk).delete()
    messages.success(request, "تم حذف الدفعة")
    return redirect("billing:payees")
