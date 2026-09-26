from django.db import models
from django.conf import settings
from django.utils import timezone
from patients.models import Patient
from surgeries.models import Surgery


class FollowUp(models.Model):
    """موعد ومحضر متابعة للمريض، يمكن ربطه بعملية سابقة"""

    class VisitStatus(models.TextChoices):
        SCHEDULED = "SCHEDULED", "مجدولة"
        CHECKED_IN = "CHECKED_IN", "حضر - في الانتظار"
        IN_CONSULTATION = "IN_CONSULTATION", "مع الطبيب"
        COMPLETED = "COMPLETED", "تمت"
        CANCELLED = "CANCELLED", "ملغاة"
        NO_SHOW = "NO_SHOW", "لم يحضر"

    class PatientTrend(models.TextChoices):
        IMPROVING = "IMPROVING", "تحسن"
        STABLE = "STABLE", "استقرار"
        DETERIORATING = "DETERIORATING", "تدهور"

    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="followups")
    doctor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        related_name="followups", verbose_name="الطبيب المعالج"
    )
    related_surgery = models.ForeignKey(
        Surgery, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="followups", verbose_name="مرتبطة بعملية سابقة"
    )

    scheduled_at = models.DateTimeField(verbose_name="تاريخ ووقت الموعد")
    status = models.CharField(max_length=20, choices=VisitStatus.choices, default=VisitStatus.SCHEDULED)
    checked_in_at = models.DateTimeField(null=True, blank=True, verbose_name="وقت الحضور")

    visit_notes = models.TextField(blank=True, verbose_name="ملاحظات الزيارة")
    requested_tests = models.TextField(blank=True, verbose_name="الفحوصات المطلوبة")
    results = models.TextField(blank=True, verbose_name="النتائج")
    recommendations = models.TextField(blank=True, verbose_name="التوصيات")

    patient_trend = models.CharField(
        max_length=20, choices=PatientTrend.choices, blank=True, verbose_name="اتجاه حالة المريض"
    )

    next_followup_date = models.DateTimeField(null=True, blank=True, verbose_name="تاريخ المتابعة القادمة")
    reminder_sent = models.BooleanField(default=False, verbose_name="تم إرسال التذكير")
    reminder_sent_at = models.DateTimeField(null=True, blank=True, verbose_name="وقت إرسال التذكير")
    reminder_sent_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+", verbose_name="أرسل التذكير",
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "متابعة"
        verbose_name_plural = "المتابعات"
        ordering = ["-scheduled_at"]

    def __str__(self):
        return f"متابعة {self.patient.full_name} - {timezone.localtime(self.scheduled_at):%Y-%m-%d %H:%M}"
