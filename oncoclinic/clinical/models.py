from django.conf import settings
from django.db import models
from django.utils import timezone

from patients.models import Diagnosis, Patient


class Drug(models.Model):
    """Drug list for prescriptions. Default dose/duration are suggestions the doctor edits."""
    trade_name = models.CharField(max_length=200, verbose_name="الاسم التجاري")
    generic_name = models.CharField(max_length=200, blank=True, verbose_name="المادة الفعالة")
    form = models.CharField(max_length=50, blank=True, verbose_name="الشكل",
                            help_text="أقراص، كبسولات، حقن، شراب، كريم…")
    strength = models.CharField(max_length=50, blank=True, verbose_name="التركيز")
    default_dose = models.CharField(max_length=200, blank=True, verbose_name="الجرعة المقترحة")
    default_duration = models.CharField(max_length=100, blank=True, verbose_name="المدة المقترحة")
    is_active = models.BooleanField(default=True, verbose_name="يظهر في القائمة")

    class Meta:
        verbose_name = "دواء"
        verbose_name_plural = "قائمة الأدوية"
        ordering = ["trade_name", "strength"]

    @property
    def label(self):
        """Text written on the prescription, e.g. "Augmentin 1 g أقراص"."""
        return " ".join(p for p in (self.trade_name, self.strength, self.form) if p)

    def __str__(self):
        return self.label + (f" ({self.generic_name})" if self.generic_name else "")


class Prescription(models.Model):
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="prescriptions")
    doctor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                               related_name="+", verbose_name="الطبيب")
    created_at = models.DateTimeField(default=timezone.now, verbose_name="التاريخ")
    diagnosis = models.CharField(max_length=200, blank=True, verbose_name="التشخيص")
    notes = models.TextField(blank=True, verbose_name="تعليمات عامة",
                             help_text="مثال: راحة تامة، الغيار كل يومين، ميعاد المتابعة")

    class Meta:
        verbose_name = "روشتة"
        verbose_name_plural = "الروشتات"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.patient.file_number} - {timezone.localtime(self.created_at):%Y-%m-%d}"


class PrescriptionItem(models.Model):
    prescription = models.ForeignKey(Prescription, on_delete=models.CASCADE, related_name="items")
    drug = models.ForeignKey(Drug, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    drug_name = models.CharField(max_length=250, verbose_name="الدواء")
    dose = models.CharField(max_length=200, blank=True, verbose_name="الجرعة")
    duration = models.CharField(max_length=100, blank=True, verbose_name="المدة")
    instructions = models.CharField(max_length=250, blank=True, verbose_name="ملاحظات")
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return self.drug_name


class ExamTemplate(models.Model):
    """Ready text for the exam sheet (history and clinical exam), per organ / visit type."""
    name = models.CharField(max_length=100, unique=True, verbose_name="اسم القالب")
    category = models.CharField(max_length=20, choices=Diagnosis.Category.choices,
                                default=Diagnosis.Category.OTHER, verbose_name="المجموعة")
    history_text = models.TextField(blank=True, verbose_name="نص التاريخ المرضي")
    findings_text = models.TextField(blank=True, verbose_name="نص الفحص السريري")
    is_active = models.BooleanField(default=True, verbose_name="يظهر في القائمة")
    sort_order = models.PositiveIntegerField(default=100, verbose_name="الترتيب")

    class Meta:
        verbose_name = "قالب كشف"
        verbose_name_plural = "قوالب الكشف"
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name


class TumorBoardDecision(models.Model):
    class Plan(models.TextChoices):
        SURGERY = "SURGERY", "جراحة أولًا"
        NEOADJUVANT = "NEOADJUVANT", "علاج كيماوي/هرموني قبل الجراحة"
        CHEMORADIATION = "CHEMORADIATION", "علاج كيماوي وإشعاعي"
        ADJUVANT = "ADJUVANT", "علاج مساعد بعد الجراحة"
        RADIOTHERAPY = "RADIOTHERAPY", "علاج إشعاعي"
        HORMONAL = "HORMONAL", "علاج هرموني"
        PALLIATIVE = "PALLIATIVE", "علاج تلطيفي"
        SURVEILLANCE = "SURVEILLANCE", "متابعة دورية"
        WORKUP = "WORKUP", "استكمال فحوصات"

    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="tumor_boards")
    meeting_date = models.DateField(default=timezone.localdate, verbose_name="تاريخ الاجتماع")
    plan = models.CharField(max_length=20, choices=Plan.choices, verbose_name="الخطة")
    decision = models.TextField(verbose_name="القرار والتوصيات")
    attendees = models.CharField(max_length=300, blank=True, verbose_name="الحضور")
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                    related_name="+", verbose_name="سجّله")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "قرار Tumor Board"
        verbose_name_plural = "قرارات Tumor Board"
        ordering = ["-meeting_date", "-created_at"]

    def __str__(self):
        return f"{self.patient.file_number} - {self.meeting_date} - {self.get_plan_display()}"
