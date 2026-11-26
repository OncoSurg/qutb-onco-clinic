from decimal import Decimal

from django import forms
from django.forms import BaseInlineFormSet, inlineformset_factory

from followups.models import FollowUp
from oncoclinic_core.forms import ArabicEmptyLabelMixin, DatalistInput
from oncoclinic_core.i18n import tr
from surgeries.models import Surgery
from .models import ConsultationPrice, Expense, Invoice, InvoiceItem, Payment, Payout

ItemType = InvoiceItem.ItemType


class InvoiceForm(ArabicEmptyLabelMixin, forms.ModelForm):
    class Meta:
        model = Invoice
        fields = ["patient", "related_surgery", "related_followup", "payment_method", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["patient"].queryset = self.fields["patient"].queryset.order_by("full_name")
        self.fields["payment_method"].label = "طريقة الدفع المتوقعة"

        # Surgeries / visits available for linking = this patient's only
        patient_id = self.data.get("patient") or self.initial.get("patient") or self.instance.patient_id
        patient_id = getattr(patient_id, "pk", patient_id)
        surgeries = Surgery.objects.select_related("surgery_type")
        followups = FollowUp.objects.all()
        self.fields["related_surgery"].queryset = (
            surgeries.filter(patient_id=patient_id) if patient_id else surgeries.none()
        )
        self.fields["related_followup"].queryset = (
            followups.filter(patient_id=patient_id).order_by("-scheduled_at") if patient_id else followups.none()
        )


class InvoiceItemForm(ArabicEmptyLabelMixin, forms.ModelForm):
    class Meta:
        model = InvoiceItem
        fields = ["item_type", "description", "payee", "quantity", "unit_price"]
        widgets = {
            "quantity": forms.NumberInput(attrs={"min": 1, "class": "qty"}),
            "unit_price": forms.NumberInput(attrs={"min": 0, "step": "0.01", "class": "price"}),
        }

    def clean_unit_price(self):
        price = self.cleaned_data["unit_price"]
        if price is not None and price < 0:
            raise forms.ValidationError("السعر لا يمكن أن يكون بالسالب.")
        return price


class BaseItemFormSet(BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        kept = [
            f for f in self.forms
            if f.cleaned_data and not f.cleaned_data.get("DELETE") and f.cleaned_data.get("unit_price") is not None
        ]
        if not kept:
            raise forms.ValidationError("أضف بندًا واحدًا على الأقل بسعر.")

    def save_new_objects(self, commit=True):
        # Django skips unchanged extra forms; suggested rows that already carry a price
        # (empty_permitted=False, see require_priced_rows) must be saved even if untouched.
        self.new_objects = []
        for form in self.extra_forms:
            if form.empty_permitted and not form.has_changed():
                continue
            if self.can_delete and self._should_delete_form(form):
                continue
            self.new_objects.append(self.save_new(form, commit=commit))
            if not commit:
                self.saved_forms.append(form)
        return self.new_objects


def item_formset(extra):
    return inlineformset_factory(
        Invoice, InvoiceItem, form=InvoiceItemForm, formset=BaseItemFormSet,
        extra=extra, can_delete=True,
    )


def consultation_price(kind):
    row = ConsultationPrice.objects.filter(consultation_type=kind).first()
    return row.price if row else None


def suggested_items(surgery=None, followup=None):
    """Starting rows for a new invoice. Rows without a price are optional ("if any")."""
    if surgery:
        assistants = "، ".join(a.get_full_name() or a.username for a in surgery.assistant_surgeons.all())
        return [
            dict(item_type=ItemType.SURGERY, description=surgery.surgery_type.name,
                 quantity=1, unit_price=surgery.surgery_type.default_price),
            dict(item_type=ItemType.ANESTHESIOLOGIST, description="أتعاب طبيب التخدير",
                 payee=surgery.anesthesiologist, quantity=1),
            dict(item_type=ItemType.ASSISTANTS, description="أتعاب الجراحين المساعدين",
                 payee=assistants, quantity=1),
            dict(item_type=ItemType.ANESTHESIA, description="أدوية وغازات التخدير", quantity=1),
            dict(item_type=ItemType.EQUIPMENT_RENTAL, description="إيجار أجهزة طبية", quantity=1),
            dict(item_type=ItemType.SUPPLIES, description="مستلزمات طبية", quantity=1),
        ]
    if followup:
        # the visit's own type and price (كشف / إعادة), as «تحصيل الكشف» charges it
        from .visits import visit_prices
        return [dict(item_type=ItemType.CONSULTATION, description=followup.get_visit_type_display(),
                     quantity=1, unit_price=visit_prices()[followup.visit_type])]
    # a free invoice (other charges): visit fees are collected from the visit itself
    return []


def require_priced_rows(formset):
    """Suggested rows that already carry a price must be filled; unpriced ones stay optional."""
    for form in formset.forms:
        if form.initial.get("unit_price") is not None:
            form.empty_permitted = False
    return formset


class PaymentForm(ArabicEmptyLabelMixin, forms.ModelForm):
    class Meta:
        model = Payment
        fields = ["amount", "method"]
        widgets = {"amount": forms.NumberInput(attrs={"min": "0.01", "step": "0.01"})}

    def __init__(self, *args, remaining=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.remaining = remaining

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if amount <= Decimal("0"):
            raise forms.ValidationError("أدخل مبلغًا أكبر من صفر.")
        if self.remaining is not None and amount > self.remaining:
            raise forms.ValidationError(tr("المبلغ أكبر من المتبقي على الفاتورة ({0}).").format(f"{self.remaining:,.2f}"))
        return amount


class ExpenseForm(ArabicEmptyLabelMixin, forms.ModelForm):
    class Meta:
        model = Expense
        fields = ["date", "category", "description", "amount", "method", "paid_to"]
        widgets = {
            "date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "amount": forms.NumberInput(attrs={"min": "0.01", "step": "0.01"}),
        }

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if amount <= 0:
            raise forms.ValidationError("أدخل مبلغًا أكبر من صفر.")
        return amount


class PayoutForm(ArabicEmptyLabelMixin, forms.ModelForm):
    class Meta:
        model = Payout
        fields = ["date", "payee", "item_type", "amount", "method", "notes"]
        widgets = {
            "date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "amount": forms.NumberInput(attrs={"min": "0.01", "step": "0.01"}),
        }

    def __init__(self, *args, **kwargs):
        from .ledger import known_payees
        super().__init__(*args, **kwargs)
        self.fields["payee"].widget = DatalistInput(options=known_payees())
        self.fields["payee"].help_text = "اكتب الاسم كما هو مكتوب في الفواتير حتى يُخصم من مستحقاته"

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if amount <= 0:
            raise forms.ValidationError("أدخل مبلغًا أكبر من صفر.")
        return amount
