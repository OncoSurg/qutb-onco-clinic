from django.db import models
from django.conf import settings
from django.utils import timezone
from patients.models import Patient


class SurgeryType(models.Model):
    """قائمة أنواع العمليات وأسعارها - قابلة للتعديل من لوحة التحكم"""
    name = models.CharField(max_length=200, verbose_name="اسم العملية")
    default_price = models.DecimalField(max_digits=12, decimal_places=2, verbose_name="السعر الافتراضي")
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name = "نوع عملية"
        verbose_name_plural = "أنواع العمليات (قائمة الأسعار)"

    def __str__(self):
        return f"{self.name} - {self.default_price}"


class Surgery(models.Model):
    """تسجيل عملية جراحية مرتبطة بملف المريض"""

    class AnesthesiaType(models.TextChoices):
        GENERAL = "GENERAL", "عام"
        LOCAL = "LOCAL", "موضعي"
        REGIONAL = "REGIONAL", "إقليمي"

    class Outcome(models.TextChoices):
        SUCCESS = "SUCCESS", "ناجحة"
        PARTIAL = "PARTIAL", "نجاح جزئي"
        COMPLICATED = "COMPLICATED", "حدثت مضاعفات"

    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="surgeries")
    surgery_type = models.ForeignKey(SurgeryType, on_delete=models.PROTECT, related_name="surgeries")

    date = models.DateTimeField(verbose_name="تاريخ ووقت العملية")
    lead_surgeon = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        related_name="lead_surgeries", verbose_name="الجراح الرئيسي"
    )
    anesthesiologist = models.CharField(max_length=200, blank=True, verbose_name="طبيب التخدير")
    assistant_surgeons = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, related_name="assisted_surgeries", verbose_name="الجراحون المساعدون"
    )
    anesthesia_type = models.CharField(max_length=20, choices=AnesthesiaType.choices)
    duration_minutes = models.PositiveIntegerField(verbose_name="مدة العملية (بالدقائق)")
    complications = models.TextField(blank=True, verbose_name="المضاعفات إن وجدت")
    # Blank until the surgery has been done
    outcome = models.CharField(
        max_length=20, choices=Outcome.choices, blank=True, default="", verbose_name="نتيجة العملية"
    )

    pre_op_notes = models.TextField(blank=True, verbose_name="ملاحظات ما قبل العملية")

    # Informed consent (printed from the surgery page, signed on paper, recorded here)
    consent_risks = models.TextField(blank=True, verbose_name="المضاعفات المحتملة التي شُرحت للمريض")
    consent_signed_at = models.DateTimeField(null=True, blank=True, verbose_name="تاريخ توقيع الإقرار")
    consent_witness = models.CharField(max_length=200, blank=True, verbose_name="الشاهد")
    consent_recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                            blank=True, related_name="+", verbose_name="سجّل التوقيع")
    post_op_notes = models.TextField(blank=True, verbose_name="ملاحظات ما بعد العملية")

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "عملية جراحية"
        verbose_name_plural = "العمليات الجراحية"
        ordering = ["-date"]

    @property
    def is_upcoming(self):
        return self.date >= timezone.now()

    def __str__(self):
        return f"{self.surgery_type.name} - {self.patient.full_name} ({timezone.localtime(self.date):%Y-%m-%d})"


def surgery_attachment_path(instance, filename):
    return f"surgeries/{instance.surgery.patient.file_number}/{instance.surgery.id}/{filename}"


class SurgeryAttachment(models.Model):
    """صور أو تقارير متعلقة بالعملية"""
    surgery = models.ForeignKey(Surgery, on_delete=models.CASCADE, related_name="attachments")
    title = models.CharField(max_length=200)
    file = models.FileField(upload_to=surgery_attachment_path)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "مرفق عملية"
        verbose_name_plural = "مرفقات العمليات"

    def __str__(self):
        return f"{self.surgery} - {self.title}"
