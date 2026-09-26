from datetime import date

from django.db import models
from django.conf import settings


class Patient(models.Model):
    """ملف المريض الأساسي + التاريخ المرضي + بيانات الورم الأولية"""

    class Gender(models.TextChoices):
        MALE = "M", "ذكر"
        FEMALE = "F", "أنثى"

    # رقم الملف الطبي الفريد - يُنشأ تلقائيًا عند الحفظ (مثال: ONC-000123)
    file_number = models.CharField(max_length=20, unique=True, editable=False, verbose_name="رقم الملف الطبي")

    full_name = models.CharField(max_length=200, verbose_name="الاسم الكامل")
    national_id = models.CharField(max_length=30, unique=True, verbose_name="الرقم القومي / الهوية")
    birth_date = models.DateField(verbose_name="تاريخ الميلاد")
    gender = models.CharField(max_length=1, choices=Gender.choices, verbose_name="الجنس")
    phone = models.CharField(max_length=20, verbose_name="رقم الهاتف")
    address = models.TextField(blank=True, verbose_name="العنوان")
    email = models.EmailField(blank=True, verbose_name="البريد الإلكتروني")

    # التاريخ المرضي
    chronic_diseases = models.TextField(blank=True, verbose_name="الأمراض المزمنة")
    allergies = models.TextField(blank=True, verbose_name="الحساسية")
    current_medications = models.TextField(blank=True, verbose_name="الأدوية الحالية")
    family_cancer_history = models.TextField(blank=True, verbose_name="التاريخ العائلي للسرطان")

    # بيانات الورم الأولية
    tumor_type = models.CharField(max_length=200, blank=True, verbose_name="نوع الورم / التشخيص الأولي")
    tumor_stage = models.CharField(max_length=50, blank=True, verbose_name="المرحلة (Stage)")
    tumor_location = models.CharField(max_length=200, blank=True, verbose_name="موقع الورم")

    # Oncology treatment given outside the clinic
    treating_oncologist = models.CharField(max_length=200, blank=True, verbose_name="طبيب الأورام المعالج")
    treating_center = models.CharField(max_length=200, blank=True, verbose_name="المستشفى / المركز المعالج")
    chemotherapy_given = models.TextField(
        blank=True, verbose_name="العلاج الكيماوي المُعطى",
        help_text="البروتوكول، عدد الجرعات، التواريخ، الاستجابة أو المضاعفات"
    )
    radiotherapy_given = models.TextField(
        blank=True, verbose_name="العلاج الإشعاعي المُعطى",
        help_text="الموضع، الجرعة / عدد الجلسات (مثال: 50 Gy / 25#)، التواريخ، المركز"
    )

    class Status(models.TextChoices):
        IMPROVING = "IMPROVING", "تحسن"
        STABLE = "STABLE", "استقرار"
        DETERIORATING = "DETERIORATING", "تدهور"
        UNDER_EVALUATION = "UNDER_EVALUATION", "تحت التقييم"

    current_status = models.CharField(
        max_length=30, choices=Status.choices, default=Status.UNDER_EVALUATION,
        verbose_name="الحالة الحالية"
    )

    registered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="registered_patients"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "مريض"
        verbose_name_plural = "المرضى"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["full_name"]),
            models.Index(fields=["phone"]),
        ]

    def save(self, *args, **kwargs):
        if not self.file_number:
            last = Patient.objects.order_by("id").last()
            next_id = (last.id + 1) if last else 1
            self.file_number = f"ONC-{next_id:06d}"
        super().save(*args, **kwargs)

    @property
    def age(self):
        if not self.birth_date:
            return None
        t = date.today()
        b = self.birth_date
        return t.year - b.year - ((t.month, t.day) < (b.month, b.day))

    def __str__(self):
        return f"{self.file_number} - {self.full_name}"


def patient_attachment_path(instance, filename):
    return f"patients/{instance.patient.file_number}/attachments/{filename}"


class PatientAttachment(models.Model):
    """مرفقات المريض: تقارير أشعة، تحاليل، تقارير مرضية...الخ"""

    class AttachmentType(models.TextChoices):
        RADIOLOGY = "RADIOLOGY", "تقرير أشعة"
        LAB = "LAB", "تحليل معملي"
        PATHOLOGY = "PATHOLOGY", "تقرير مرضي"
        OTHER = "OTHER", "أخرى"

    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="attachments")
    attachment_type = models.CharField(max_length=20, choices=AttachmentType.choices, default=AttachmentType.OTHER)
    title = models.CharField(max_length=200, verbose_name="عنوان المرفق")
    file = models.FileField(upload_to=patient_attachment_path)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)

    class Meta:
        verbose_name = "مرفق مريض"
        verbose_name_plural = "مرفقات المرضى"

    def __str__(self):
        return f"{self.patient.file_number} - {self.title}"
