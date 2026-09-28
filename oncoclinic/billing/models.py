from decimal import Decimal

from django.db import models
from django.db.models import Sum
from django.conf import settings
from django.utils import timezone
from patients.models import Patient
from surgeries.models import Surgery
from followups.models import FollowUp


class ConsultationPrice(models.Model):
    """أسعار الكشف/الاستشارة حسب النوع - قابلة للتعديل"""

    class ConsultationType(models.TextChoices):
        INITIAL = "INITIAL", "كشف أولي"
        FOLLOWUP = "FOLLOWUP", "كشف متابعة"
        EMERGENCY = "EMERGENCY", "استشارة طارئة"

    consultation_type = models.CharField(max_length=20, choices=ConsultationType.choices, unique=True)
    price = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        verbose_name = "سعر كشف"
        verbose_name_plural = "أسعار الكشوفات"

    def __str__(self):
        return f"{self.get_consultation_type_display()} - {self.price}"


class Invoice(models.Model):
    """فاتورة المريض: تشمل الكشف والعملية وأي خدمات إضافية"""

    class PaymentMethod(models.TextChoices):
        CASH = "CASH", "نقدي"
        TRANSFER = "TRANSFER", "تحويل بنكي"
        INSURANCE = "INSURANCE", "تأمين"
        CARD = "CARD", "بطاقة"

    class PaymentStatus(models.TextChoices):
        PAID = "PAID", "مدفوع بالكامل"
        PARTIAL = "PARTIAL", "مدفوع جزئيًا"
        UNPAID = "UNPAID", "غير مدفوع"

    invoice_number = models.CharField(max_length=20, unique=True, editable=False, verbose_name="رقم الفاتورة")
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="invoices", verbose_name="المريض")
    related_followup = models.ForeignKey(
        FollowUp, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="متابعة مرتبطة"
    )
    related_surgery = models.ForeignKey(
        Surgery, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="عملية مرتبطة"
    )

    payment_method = models.CharField(
        max_length=20, choices=PaymentMethod.choices, default=PaymentMethod.CASH, verbose_name="طريقة الدفع"
    )
    # payment_status and amount_paid are derived from Payment rows (see refresh_payment_totals)
    payment_status = models.CharField(
        max_length=20, choices=PaymentStatus.choices, default=PaymentStatus.UNPAID, verbose_name="حالة الدفع"
    )
    amount_paid = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name="المدفوع")
    notes = models.TextField(blank=True, verbose_name="ملاحظات")

    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "فاتورة"
        verbose_name_plural = "الفواتير"
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.invoice_number:
            last = Invoice.objects.order_by("id").last()
            next_id = (last.id + 1) if last else 1
            self.invoice_number = f"INV-{next_id:06d}"
        super().save(*args, **kwargs)

    @property
    def total_amount(self):
        return sum(item.total_price for item in self.items.all())

    @property
    def remaining_amount(self):
        return self.total_amount - self.amount_paid

    def refresh_payment_totals(self):
        """Recompute amount_paid and payment_status from the recorded payments."""
        paid = self.payments.aggregate(total=Sum("amount"))["total"] or Decimal("0")
        total = self.total_amount
        if paid <= 0:
            status = self.PaymentStatus.UNPAID
        elif paid >= total:
            status = self.PaymentStatus.PAID
        else:
            status = self.PaymentStatus.PARTIAL
        self.amount_paid = paid
        self.payment_status = status
        self.save(update_fields=["amount_paid", "payment_status"])

    def payee_breakdown(self):
        """Amounts owed to others (anesthesiologist, assistants, suppliers) and the clinic's net."""
        owed = {}
        for item in self.items.all():
            if item.item_type in InvoiceItem.PASS_THROUGH_TYPES:
                key = (item.get_item_type_display(), item.payee or "—")
                owed[key] = owed.get(key, Decimal("0")) + item.total_price
        rows = [{"type": t, "payee": p, "amount": a} for (t, p), a in owed.items()]
        return rows, self.total_amount - sum(owed.values(), Decimal("0"))

    def __str__(self):
        return f"{self.invoice_number} - {self.patient.full_name}"


class InvoiceItem(models.Model):
    """بند داخل الفاتورة: كشف / عملية / تحاليل / أشعة / أدوية / إقامة ...الخ"""

    class ItemType(models.TextChoices):
        CONSULTATION = "CONSULTATION", "كشف / استشارة"
        SURGERY = "SURGERY", "عملية جراحية"
        ANESTHESIOLOGIST = "ANESTHESIOLOGIST", "أتعاب طبيب التخدير"
        ASSISTANTS = "ASSISTANTS", "أتعاب الجراحين المساعدين"
        ANESTHESIA = "ANESTHESIA", "التخدير (أدوية وغازات)"
        EQUIPMENT_RENTAL = "EQUIPMENT_RENTAL", "إيجار أجهزة طبية"
        SUPPLIES = "SUPPLIES", "شراء مستلزمات طبية"
        LAB = "LAB", "تحاليل"
        RADIOLOGY = "RADIOLOGY", "أشعة"
        MEDICATION = "MEDICATION", "أدوية"
        ACCOMMODATION = "ACCOMMODATION", "إقامة"
        OTHER = "OTHER", "أخرى"

    # Amounts collected on behalf of someone else (paid out by the clinic)
    PASS_THROUGH_TYPES = {
        ItemType.ANESTHESIOLOGIST, ItemType.ASSISTANTS, ItemType.EQUIPMENT_RENTAL, ItemType.SUPPLIES,
    }

    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="items")
    item_type = models.CharField(max_length=20, choices=ItemType.choices, verbose_name="نوع البند")
    description = models.CharField(max_length=255, verbose_name="البيان")
    payee = models.CharField(
        max_length=200, blank=True, verbose_name="المستحق",
        help_text="اسم طبيب التخدير أو المساعدين أو الشركة المورِّدة، إن وُجد",
    )
    quantity = models.PositiveIntegerField(default=1, verbose_name="الكمية")
    unit_price = models.DecimalField(max_digits=12, decimal_places=2, verbose_name="سعر الوحدة")

    class Meta:
        verbose_name = "بند فاتورة"
        verbose_name_plural = "بنود الفواتير"

    @property
    def total_price(self):
        return self.quantity * self.unit_price

    def __str__(self):
        return f"{self.description} x{self.quantity}"


class Payment(models.Model):
    """سجل دفعات الفاتورة (يدعم الدفع الجزئي على أكثر من دفعة)"""
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="payments")
    amount = models.DecimalField(max_digits=12, decimal_places=2, verbose_name="المبلغ")
    method = models.CharField(max_length=20, choices=Invoice.PaymentMethod.choices, verbose_name="طريقة الدفع")
    paid_at = models.DateTimeField(auto_now_add=True)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)

    class Meta:
        verbose_name = "دفعة"
        verbose_name_plural = "الدفعات"
        ordering = ["-paid_at"]

    def __str__(self):
        return f"{self.invoice.invoice_number} - {self.amount}"


class Expense(models.Model):
    """Clinic running costs (rent, salaries, utilities...), for the real net profit."""

    class Category(models.TextChoices):
        RENT = "RENT", "إيجار"
        SALARIES = "SALARIES", "مرتبات"
        UTILITIES = "UTILITIES", "كهرباء ومياه وإنترنت وتليفون"
        SUPPLIES = "SUPPLIES", "مستلزمات وأدوات"
        MAINTENANCE = "MAINTENANCE", "صيانة"
        MARKETING = "MARKETING", "دعاية وإعلان"
        FEES = "FEES", "ضرائب ورسوم واشتراكات"
        OTHER = "OTHER", "أخرى"

    date = models.DateField(default=timezone.localdate, verbose_name="التاريخ")
    category = models.CharField(max_length=20, choices=Category.choices, verbose_name="النوع")
    description = models.CharField(max_length=250, verbose_name="البيان")
    amount = models.DecimalField(max_digits=12, decimal_places=2, verbose_name="المبلغ")
    method = models.CharField(max_length=20, choices=Invoice.PaymentMethod.choices,
                              default=Invoice.PaymentMethod.CASH, verbose_name="طريقة الدفع")
    paid_to = models.CharField(max_length=200, blank=True, verbose_name="المدفوع له")
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                    related_name="+", verbose_name="سجّله")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "مصروف"
        verbose_name_plural = "المصروفات"
        ordering = ["-date", "-created_at"]

    def __str__(self):
        return f"{self.date} - {self.get_category_display()} - {self.amount}"


class Payout(models.Model):
    """Money paid to someone whose share was collected on invoices (InvoiceItem.PASS_THROUGH_TYPES):
    anesthesiologist, assistants, equipment rental, supplies. Matched to their dues by payee name."""

    date = models.DateField(default=timezone.localdate, verbose_name="التاريخ")
    payee = models.CharField(max_length=200, verbose_name="المستحق")
    item_type = models.CharField(
        max_length=20, verbose_name="عن",
        choices=[(t.value, t.label) for t in InvoiceItem.ItemType if t in InvoiceItem.PASS_THROUGH_TYPES],
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2, verbose_name="المبلغ")
    method = models.CharField(max_length=20, choices=Invoice.PaymentMethod.choices,
                              default=Invoice.PaymentMethod.CASH, verbose_name="طريقة الدفع")
    notes = models.CharField(max_length=250, blank=True, verbose_name="ملاحظات")
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                    related_name="+", verbose_name="سجّله")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "دفعة لمستحق"
        verbose_name_plural = "المدفوع للغير"
        ordering = ["-date", "-created_at"]

    def save(self, *args, **kwargs):
        self.payee = self.payee.strip()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.date} - {self.payee} - {self.amount}"
