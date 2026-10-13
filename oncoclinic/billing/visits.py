"""Consultation fee of a visit: an invoice (one CONSULTATION item) and, when collected on the spot,
its payment, so the fee counts in the day's revenue (billing.reports: collected = payments by date)."""
from decimal import Decimal

from django.db import transaction

from patients.models import VisitType
from .models import ConsultationPrice, Invoice, InvoiceItem, Payment

PRICE_FOR = {
    VisitType.EXAM: ConsultationPrice.ConsultationType.INITIAL,
    VisitType.REVISIT: ConsultationPrice.ConsultationType.FOLLOWUP,
}


def visit_prices():
    """{visit type: price} from the clinic's price list (admin → أسعار الكشوفات); 0 when not set and
    for the free visit types (فتح ملف, متابعة عملية)."""
    prices = dict(ConsultationPrice.objects.values_list("consultation_type", "price"))
    return {vt: prices.get(PRICE_FOR.get(vt), Decimal("0")) for vt in VisitType}


def visit_invoice(visit):
    return visit.invoice_set.filter(items__item_type=InvoiceItem.ItemType.CONSULTATION).first()


def charge_visit(visit, amount, user, collected=True, method=Invoice.PaymentMethod.CASH):
    """Invoice the visit's fee (and record the payment when collected). Returns the invoice, or None
    for a zero amount or a visit already charged."""
    amount = Decimal(amount or 0)
    if amount <= 0 or visit_invoice(visit):
        return None
    with transaction.atomic():
        invoice = Invoice.objects.create(patient=visit.patient, related_followup=visit, issued_by=user,
                                         payment_method=method)
        InvoiceItem.objects.create(invoice=invoice, item_type=InvoiceItem.ItemType.CONSULTATION,
                                   description=visit.get_visit_type_display(), unit_price=amount)
        if collected:
            Payment.objects.create(invoice=invoice, amount=amount, method=method, received_by=user)
        invoice.refresh_payment_totals()
    return invoice


def annotate_fees(visits):
    """For visit rows: f.fee_charged (a consultation invoice exists) and f.fee_price (price-list fee)."""
    visits = list(visits)
    charged = set(Invoice.objects.filter(related_followup__in=[v.pk for v in visits],
                                         items__item_type=InvoiceItem.ItemType.CONSULTATION)
                  .values_list("related_followup_id", flat=True))
    prices = visit_prices()
    for v in visits:
        v.fee_charged = v.pk in charged
        v.fee_price = prices.get(v.visit_type, Decimal("0"))
    return visits
