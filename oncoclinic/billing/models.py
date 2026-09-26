from django.db import models
from django.conf import settings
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

    invoice_number = models.CharField(max_length=20, unique=True, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="invoices")
    related_followup = models.ForeignKey(FollowUp, on_delete=models.SET_NULL, null=True, blank=True)
    related_surgery = models.ForeignKey(Surgery, on_delete=models.SET_NULL, null=True, blank=True)

    payment_method = models.CharField(max_length=20, choices=PaymentMethod.choices, default=PaymentMethod.CASH)
    payment_status = models.CharField(max_length=20, choices=PaymentStatus.choices, default=PaymentStatus.UNPAID)
    amount_paid = models.DecimalField(max_digits=12, decimal_places=2, default=0)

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

    def __str__(self):
        return f"{self.invoice_number} - {self.patient.full_name}"


class InvoiceItem(models.Model):
    """بند داخل الفاتورة: كشف / عملية / تحاليل / أشعة / أدوية / إقامة ...الخ"""

    class ItemType(models.TextChoices):
        CONSULTATION = "CONSULTATION", "كشف / استشارة"
        SURGERY = "SURGERY", "عملية جراحية"
        LAB = "LAB", "تحاليل"
        RADIOLOGY = "RADIOLOGY", "أشعة"
        MEDICATION = "MEDICATION", "أدوية"
        ACCOMMODATION = "ACCOMMODATION", "إقامة"
        OTHER = "OTHER", "أخرى"

    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="items")
    item_type = models.CharField(max_length=20, choices=ItemType.choices)
    description = models.CharField(max_length=255)
    quantity = models.PositiveIntegerField(default=1)
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)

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
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    method = models.CharField(max_length=20, choices=Invoice.PaymentMethod.choices)
    paid_at = models.DateTimeField(auto_now_add=True)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)

    class Meta:
        verbose_name = "دفعة"
        verbose_name_plural = "الدفعات"
        ordering = ["-paid_at"]

    def __str__(self):
        return f"{self.invoice.invoice_number} - {self.amount}"
