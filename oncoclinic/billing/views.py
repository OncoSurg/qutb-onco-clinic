from decimal import Decimal
from urllib.parse import urlencode

from django.contrib import messages
from accounts.permissions import role_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import DecimalField, ExpressionWrapper, F, Q, Sum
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
from .forms import InvoiceForm, PaymentForm, item_formset, require_priced_rows, suggested_items
from .models import Invoice, Payment
from .reports import build_report, parse_period

STATUS_FILTERS = [("open", "عليها مستحقات"), ("PAID", "مدفوعة بالكامل"), ("all", "الكل")]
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
    status = request.GET.get("status", "open")
    if status not in dict(STATUS_FILTERS):
        status = "open"
    q = request.GET.get("q", "").strip()

    invoices = with_totals(Invoice.objects.select_related("patient", "related_surgery__surgery_type"))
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

    context = {
        "page": Paginator(invoices, 25).get_page(request.GET.get("page")),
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
        messages.success(request, f"تم إصدار الفاتورة {invoice.invoice_number} للمريض {invoice.patient.full_name}")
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
        messages.success(request, f"تم تسجيل دفعة {payment.amount:,.2f} ج.م · المتبقي {invoice.remaining_amount:,.2f} ج.م")
    else:
        messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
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
