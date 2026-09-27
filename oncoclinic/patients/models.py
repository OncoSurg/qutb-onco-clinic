from datetime import date

from django.db import IntegrityError, models, transaction
from django.db.models.functions import Length
from django.conf import settings
from django.utils import timezone


def file_number_prefix(year, month):
    """Year (last two digits) then month, read left to right: "26-9-"."""
    return f"{year % 100:02d}-{month}-"


def file_number_for(year, month, serial):
    """Year, month, then a serial that restarts every month: 26-9-0001."""
    return f"{file_number_prefix(year, month)}{serial:04d}"


def file_number_search(q, prefix=""):
    """Q() matching a file number typed with or without dashes ("2690003" finds "26-9-0003").
    prefix="patient__" when searching from a related model (invoices, surgeries)."""
    field = f"{prefix}file_number__icontains"
    query = models.Q(**{field: q})
    digits = q.replace("-", "").replace(" ", "")
    if digits.isdigit() and len(digits) >= 4:
        # The month may be one digit (26-9-…) or two (26-10-…): try both readings
        query |= models.Q(**{field: f"{digits[:2]}-{digits[2]}-{digits[3:]}"})
        if len(digits) >= 5 and 10 <= int(digits[2:4]) <= 12:
            query |= models.Q(**{field: f"{digits[:2]}-{digits[2:4]}-{digits[4:]}"})
    return query


def next_file_number(on=None):
    day = on or timezone.localdate()
    prefix = file_number_prefix(day.year, day.month)  # "26-1-" never matches "26-10-…"
    last = (
        Patient.objects.filter(file_number__startswith=prefix)
        .order_by(Length("file_number").desc(), "-file_number")  # "…-10000" after "…-9999"
        .values_list("file_number", flat=True).first()
    )
    serial = int(last[len(prefix):]) + 1 if last else 1
    return file_number_for(day.year, day.month, serial)


class Patient(models.Model):
    """ملف المريض الأساسي + التاريخ المرضي + بيانات الورم الأولية"""

    class Gender(models.TextChoices):
        MALE = "M", "ذكر"
        FEMALE = "F", "أنثى"

    # Unique file number, generated on first save: year-month-serial, serial restarts monthly (26-9-0001)
    file_number = models.CharField(max_length=20, unique=True, editable=False, verbose_name="رقم الملف الطبي")

    full_name = models.CharField(max_length=200, verbose_name="الاسم الكامل")
    national_id = models.CharField(max_length=30, unique=True, verbose_name="الرقم القومي / الهوية")
    birth_date = models.DateField(verbose_name="تاريخ الميلاد")
    gender = models.CharField(max_length=1, choices=Gender.choices, verbose_name="الجنس")
    phone = models.CharField(max_length=20, verbose_name="رقم الهاتف")
    address = models.TextField(blank=True, verbose_name="العنوان")
    # Structured place for statistics (the free-text address can't be grouped)
    area = models.CharField(
        max_length=100, blank=True, db_index=True, verbose_name="المركز / المدينة",
        help_text="اختر من القائمة أو اكتب اسم المكان",
    )
    referring_doctor = models.CharField(
        max_length=200, blank=True, db_index=True, verbose_name="الطبيب المحوِّل",
        help_text="الطبيب الذي حوّل المريض إلى العيادة، إن وُجد",
    )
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
        if self.file_number:
            return super().save(*args, **kwargs)
        # Two receptionists registering at the same moment could pick the same number:
        # the unique constraint rejects the second one, which then takes the next number.
        for attempt in range(5):
            self.file_number = next_file_number()
            try:
                with transaction.atomic():
                    return super().save(*args, **kwargs)
            except IntegrityError:
                taken = Patient.objects.filter(file_number=self.file_number).exists()
                self.file_number = ""
                if not taken or attempt == 4:
                    raise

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
