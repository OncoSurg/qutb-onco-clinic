"""Dues to others (مستحقات الغير): what each payee is owed from invoice items vs what was paid out.

Dues come from InvoiceItem rows of the pass-through types (anesthesiologist, assistants,
equipment rental, supplies), grouped by the payee name written on the item. Payouts are matched
by the same name, so the payout form suggests the names exactly as written on invoices.
"""
from decimal import Decimal

from django.db.models import DecimalField, F, Sum

from oncoclinic_core.i18n import tr
from .models import InvoiceItem, Payout

MONEY = DecimalField(max_digits=14, decimal_places=2)
UNNAMED = "بدون اسم مستحق"


def payee_balances():
    """All-time rows [{payee, types, due, paid, remaining}], largest remaining first."""
    rows = {}
    types = dict(InvoiceItem.ItemType.choices)

    def row(name):
        key = (name or "").strip() or UNNAMED
        return rows.setdefault(key, {"payee": key, "types": set(), "codes": set(), "due": Decimal("0"), "paid": Decimal("0")})

    for item in (InvoiceItem.objects.filter(item_type__in=InvoiceItem.PASS_THROUGH_TYPES).order_by()
                 .values("payee", "item_type")
                 .annotate(total=Sum(F("quantity") * F("unit_price"), output_field=MONEY))):
        r = row(item["payee"])
        r["due"] += item["total"] or 0
        r["types"].add(types[item["item_type"]])
        r["codes"].add(item["item_type"])
    for p in Payout.objects.order_by().values("payee", "item_type").annotate(total=Sum("amount")):
        r = row(p["payee"])
        r["paid"] += p["total"] or 0
        r["types"].add(types[p["item_type"]])
        r["codes"].add(p["item_type"])

    result = []
    for r in rows.values():
        r["remaining"] = r["due"] - r["paid"]
        r["types"] = tr("، ").join(sorted(tr(t) for t in r["types"]))
        r["type_code"] = next(iter(r["codes"])) if len(r["codes"]) == 1 else ""  # prefill the payout form
        r["unnamed"] = r["payee"] == UNNAMED
        result.append(r)
    return sorted(result, key=lambda r: (-r["remaining"], r["payee"]))


def known_payees():
    """Payee names as written on invoices and payouts, for suggestions."""
    names = set(InvoiceItem.objects.filter(item_type__in=InvoiceItem.PASS_THROUGH_TYPES)
                .exclude(payee="").values_list("payee", flat=True))
    names |= set(Payout.objects.values_list("payee", flat=True))
    return sorted(n.strip() for n in names if n.strip())
