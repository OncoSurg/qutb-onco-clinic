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


class VisitType(models.TextChoices):
    """First examination or a return visit, recorded by reception (appointments) and the doctor (exam sheet)."""
    EXAM = "EXAM", "كشف"
    REVISIT = "REVISIT", "إعادة"
    FILE_OPEN = "FILE", "فتح ملف"  # no fee
    POSTOP = "POSTOP", "متابعة عملية"  # after an operation: no fee


class ComplaintArea(models.TextChoices):
    """The general diagnosis reception records (the organ / area the patient comes for); the precise
    diagnosis is the doctor's, on the exam sheet."""
    BREAST = "BREAST", "الثدي"
    THYROID = "THYROID", "الغدة الدرقية والرقبة"
    COLON = "COLON", "القولون والمستقيم"
    STOMACH = "STOMACH", "المعدة والمريء"
    HPB = "HPB", "الكبد والمرارة والبنكرياس"
    ANAL = "ANAL", "الشرج (بواسير / شرخ / ناسور)"
    HERNIA = "HERNIA", "فتق"
    SKIN = "SKIN", "كتلة بالجلد أو تحت الجلد"
    VASCULAR = "VASCULAR", "دوالي / قدم سكري"
    ABDOMEN = "ABDOMEN", "ألم بالبطن"
    UTERUS = "UTERUS", "أورام الرحم"
    OVARY = "OVARY", "أورام المبيض"
    SOFT_TISSUE = "SOFT_TISSUE", "أورام الأنسجة الرخوة"
    LYMPH = "LYMPH", "أورام الغدد الليمفاوية"
    POSTOP = "POSTOP", "متابعة بعد عملية"
    OTHER = "OTHER", "أخرى"


class ExtraComplaintArea(models.Model):
    """A general diagnosis written under «أخرى» at registration / booking: listed from then on.
    `Patient.complaint_area` stores a ComplaintArea code or, for these, the name itself."""
    name = models.CharField(max_length=60, unique=True, verbose_name="التشخيص العام")
    is_active = models.BooleanField(default=True, verbose_name="يظهر في القائمة")

    class Meta:
        verbose_name = "تشخيص عام مضاف"
        verbose_name_plural = "التشخيص العام: أنواع مضافة"
        ordering = ["name"]

    def __str__(self):
        return self.name


def complaint_area_choices():
    """The registration / booking list: the built-in areas, the ones added under «أخرى», then «أخرى…»."""
    built_in = [(code, label) for code, label in ComplaintArea.choices if code != ComplaintArea.OTHER]
    extra = [(name, name) for name in ExtraComplaintArea.objects.filter(is_active=True).values_list("name", flat=True)]
    return [*built_in, *extra, (ComplaintArea.OTHER, "أخرى… (اكتب النوع)")]


def resolve_complaint_area(value, new_text):
    """«أخرى» + a written type: the type is stored (and listed from now on); else the value as chosen."""
    text = " ".join((new_text or "").split())[:60]
    if value != ComplaintArea.OTHER or not text:
        return value or ""
    built_in = {label: code for code, label in ComplaintArea.choices}
    if text in built_in:  # typed a name already in the list
        return built_in[text]
    area, _ = ExtraComplaintArea.objects.get_or_create(name=text)
    if not area.is_active:
        area.is_active = True
        area.save(update_fields=["is_active"])
    return area.name


# general diagnosis -> the diagnosis-list group shown first on the exam sheet
AREA_TO_CATEGORY = {"BREAST": "BREAST", "THYROID": "ENDOCRINE", "COLON": "GI", "STOMACH": "GI", "HPB": "ABDOMEN",
                    "ANAL": "ANORECTAL", "HERNIA": "HERNIA", "SKIN": "SKIN_SOFT", "VASCULAR": "VASCULAR",
                    "ABDOMEN": "ABDOMEN", "SOFT_TISSUE": "SKIN_SOFT",
                    "UTERUS": "GYN", "OVARY": "GYN", "LYMPH": "LYMPH"}


class Patient(models.Model):
    """ملف المريض الأساسي + التاريخ المرضي + بيانات الورم الأولية"""

    class Gender(models.TextChoices):
        MALE = "M", "ذكر"
        FEMALE = "F", "أنثى"

    # Unique file number, generated on first save: year-month-serial, serial restarts monthly (26-9-0001)
    file_number = models.CharField(max_length=20, unique=True, editable=False, verbose_name="رقم الملف الطبي")

    full_name = models.CharField(max_length=200, verbose_name="الاسم الكامل")
    # Only the name is required: a file can be opened with missing data and completed later.
    # national_id is NULL when unknown (unique among the ones entered).
    national_id = models.CharField(max_length=30, unique=True, null=True, blank=True, verbose_name="الرقم القومي / الهوية")
    # Usually derived from the age entered at registration: 1 January of (file year - age)
    birth_date = models.DateField(null=True, blank=True, verbose_name="تاريخ الميلاد")
    gender = models.CharField(max_length=1, choices=Gender.choices, blank=True, verbose_name="الجنس")
    phone = models.CharField(max_length=20, blank=True, verbose_name="رقم الهاتف")
    # Date the file was opened (first visit); may be in the past when entering old paper files.
    # Drives the file number (year-month) and the statistics.
    registered_on = models.DateField(default=timezone.localdate, verbose_name="تاريخ فتح الملف / أول كشف")
    address = models.TextField(blank=True, verbose_name="العنوان")
    # Structured place for statistics (the free-text address can't be grouped)
    area = models.CharField(
        max_length=100, blank=True, db_index=True, verbose_name="المركز / المدينة",
        help_text="اختر من القائمة أو اكتب اسم المكان",
    )
    # the village / quarter apart from the district (area), so the statistics group by district (2026-11-26)
    village = models.CharField(max_length=100, blank=True, verbose_name="القرية / الحي")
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
    # Doctor's free-text history (complaint and course of the illness), written on the exam sheet
    present_history = models.TextField(blank=True, verbose_name="التاريخ المرضي")

    # بيانات الورم الأولية
    # a ComplaintArea code, or the name of an ExtraComplaintArea (added under «أخرى»)
    complaint_area = models.CharField(max_length=60, blank=True, verbose_name="التشخيص العام")
    tumor_type = models.CharField(max_length=200, blank=True, verbose_name="نوع الورم / التشخيص الأولي")
    # A general-surgery case: the oncology parts (TNM, receptors, chemo/radiotherapy, oncologist,
    # tumor board / MDT) are hidden from its registration form, exam sheet and medical file.
    is_general_surgery = models.BooleanField(default=False, verbose_name="حالة جراحة عامة")
    tumor_stage = models.CharField(max_length=50, blank=True, verbose_name="المرحلة (Stage)")
    tumor_location = models.CharField(max_length=200, blank=True, verbose_name="موقع الورم")

    class Side(models.TextChoices):
        RIGHT = "RIGHT", "يمين"
        LEFT = "LEFT", "شمال"
        BILATERAL = "BILATERAL", "الناحيتين"

    # the side, apart from the diagnosis, so «Rt / Lt cancer breast» count as one diagnosis (2026-11-26)
    tumor_side = models.CharField(max_length=10, choices=Side.choices, blank=True, verbose_name="الناحية")

    # Structured oncology data (TNM, pathology, receptors); tumor_stage stays the stage group
    class TNMBasis(models.TextChoices):
        CLINICAL = "c", "إكلينيكي (c)"
        PATHOLOGICAL = "p", "باثولوجي (p)"
        POST_NEOADJUVANT = "yp", "بعد العلاج المسبق (yp)"

    class Receptor(models.TextChoices):
        POSITIVE = "POS", "إيجابي"
        NEGATIVE = "NEG", "سلبي"
        EQUIVOCAL = "EQUIV", "غير حاسم"

    T_VALUES = ["TX", "T0", "Tis", "T1", "T1mi", "T1a", "T1b", "T1c", "T2", "T3", "T4", "T4a", "T4b", "T4c", "T4d"]
    N_VALUES = ["NX", "N0", "N1", "N1mi", "N1a", "N1b", "N1c", "N2", "N2a", "N2b", "N3", "N3a", "N3b", "N3c"]
    M_VALUES = ["M0", "M1", "M1a", "M1b", "M1c"]

    tnm_basis = models.CharField(max_length=2, choices=TNMBasis.choices, blank=True, verbose_name="أساس التصنيف")
    tnm_t = models.CharField(max_length=5, choices=[(v, v) for v in T_VALUES], blank=True, verbose_name="T")
    tnm_n = models.CharField(max_length=5, choices=[(v, v) for v in N_VALUES], blank=True, verbose_name="N")
    tnm_m = models.CharField(max_length=5, choices=[(v, v) for v in M_VALUES], blank=True, verbose_name="M")
    histology = models.CharField(max_length=200, blank=True, verbose_name="النوع النسيجي")
    grade = models.CharField(max_length=2, blank=True, verbose_name="الدرجة (Grade)",
                             choices=[("G1", "G1"), ("G2", "G2"), ("G3", "G3"), ("GX", "GX")])
    er_status = models.CharField(max_length=5, choices=Receptor.choices, blank=True, verbose_name="ER")
    pr_status = models.CharField(max_length=5, choices=Receptor.choices, blank=True, verbose_name="PR")
    her2_status = models.CharField(max_length=5, choices=Receptor.choices, blank=True, verbose_name="HER2")
    ki67 = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="Ki-67 %")
    pathology_ref = models.CharField(max_length=100, blank=True, verbose_name="رقم تقرير الباثولوجي")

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

    # Not on any screen since 2026-12-13 (user request); old values kept, admin only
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
            self.file_number = next_file_number(self.registered_on)
            try:
                with transaction.atomic():
                    return super().save(*args, **kwargs)
            except IntegrityError:
                taken = Patient.objects.filter(file_number=self.file_number).exists()
                self.file_number = ""
                if not taken or attempt == 4:
                    raise

    @property
    def tnm(self):
        """"pT2N1M0", or "" when nothing is recorded."""
        parts = [self.tnm_t, self.tnm_n, self.tnm_m]
        return (self.tnm_basis + "".join(parts)) if any(parts) else ""

    @property
    def receptors(self):
        pairs = [("ER", self.get_er_status_display()), ("PR", self.get_pr_status_display()),
                 ("HER2", self.get_her2_status_display())]
        text = " · ".join(f"{k} {v}" for k, v in pairs if v)
        if self.ki67 is not None:
            text += f"{' · ' if text else ''}Ki-67 {self.ki67}%"
        return text

    @property
    def current_decision(self):
        """The latest exam that recorded a surgical decision, or None."""
        return self.exams.exclude(surgical_decision="").order_by("-examined_at").first()

    @property
    def entered_later(self):
        """An old file typed in after the fact (opened on paper before being entered here)."""
        return bool(self.created_at) and timezone.localtime(self.created_at).date() != self.registered_on

    def age_at(self, day):
        if not self.birth_date:
            return None
        b = self.birth_date
        return day.year - b.year - ((day.month, day.day) < (b.month, b.day))

    @property
    def age(self):
        if not self.birth_date:
            return None
        t = date.today()
        b = self.birth_date
        return t.year - b.year - ((t.month, t.day) < (b.month, b.day))

    def get_complaint_area_display(self):
        """The built-in label for a code, else the added name as stored («أخرى» written in)."""
        return dict(ComplaintArea.choices).get(self.complaint_area, self.complaint_area)

    def __str__(self):
        return f"{self.file_number} - {self.full_name}"


def patient_attachment_path(instance, filename):
    return f"patients/{instance.patient.file_number}/attachments/{filename}"


class PatientAttachment(models.Model):
    """مرفقات المريض: تقارير أشعة، تحاليل، تقارير مرضية...الخ"""

    class AttachmentType(models.TextChoices):
        RADIOLOGY = "RADIOLOGY", "أشعة"
        LAB = "LAB", "تحاليل"
        PATHOLOGY = "PATHOLOGY", "تقرير باثولوجي"
        OTHER = "OTHER", "أخرى"

    class Source(models.TextChoices):
        CLINIC = "CLINIC", "رُفع في العيادة"
        WHATSAPP = "WHATSAPP", "واتساب من المريض"

    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="attachments")
    attachment_type = models.CharField(
        max_length=20, choices=AttachmentType.choices, default=AttachmentType.OTHER, verbose_name="النوع"
    )
    title = models.CharField(max_length=200, verbose_name="عنوان المرفق")
    file = models.FileField(upload_to=patient_attachment_path, verbose_name="الملف")
    source = models.CharField(max_length=20, choices=Source.choices, default=Source.CLINIC, verbose_name="المصدر")
    test_date = models.DateField(null=True, blank=True, verbose_name="تاريخ التحليل / الأشعة")
    uploaded_at = models.DateTimeField(auto_now_add=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)

    class Meta:
        verbose_name = "مرفق مريض"
        verbose_name_plural = "مرفقات المرضى"

    @property
    def is_image(self):
        return self.file.name.lower().rsplit(".", 1)[-1] in {"jpg", "jpeg", "png", "webp", "gif"}

    def __str__(self):
        return f"{self.patient.file_number} - {self.title}"


class Diagnosis(models.Model):
    """The diagnosis dropdown list (managed from the admin; doctors can add a missing one)."""

    class Category(models.TextChoices):
        # declaration order = order of the groups in the list (see forms.diagnosis_groups)
        BREAST = "BREAST", "الثدي"
        ENDOCRINE = "ENDOCRINE", "الرأس والرقبة والغدد الصماء"
        GI = "GI", "أورام الجهاز الهضمي والكبد والبنكرياس"
        SKIN_SOFT = "SKIN_SOFT", "الجلد والأنسجة الرخوة"
        GYN = "GYN", "أورام الرحم والمبيض"
        LYMPH = "LYMPH", "أورام الغدد الليمفاوية"
        ABDOMEN = "ABDOMEN", "جراحة عامة: المرارة والزائدة والبطن"
        HERNIA = "HERNIA", "الفتق وجدار البطن والصفن"
        ANORECTAL = "ANORECTAL", "الشرج والمستقيم"
        VASCULAR = "VASCULAR", "الأوعية الدموية والقدم السكري"
        EMERGENCY = "EMERGENCY", "الطوارئ والإصابات"
        OTHER = "OTHER", "أخرى"

    # Picking a diagnosis from these groups marks the patient as a general-surgery case (and from
    # the oncology-only group as an oncology case); other groups leave the choice to the doctor.
    GENERAL_SURGERY_CATEGORIES = {"ABDOMEN", "HERNIA", "ANORECTAL", "VASCULAR", "EMERGENCY"}
    ONCOLOGY_CATEGORIES = {"GI", "GYN", "LYMPH"}

    name = models.CharField(max_length=200, unique=True, verbose_name="التشخيص")
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.OTHER, verbose_name="المجموعة")
    is_active = models.BooleanField(default=True, verbose_name="يظهر في القائمة")
    sort_order = models.PositiveIntegerField(default=100, verbose_name="الترتيب")

    class Meta:
        verbose_name = "تشخيص"
        verbose_name_plural = "قائمة التشخيصات"
        ordering = ["category", "sort_order", "name"]

    def __str__(self):
        return self.name


class ClinicalExam(models.Model):
    """One clinical examination (الفحص السريري), dated and signed by the doctor, with the surgical
    decision taken at that visit (the latest one is the patient's current decision)."""

    class SurgicalDecision(models.TextChoices):
        OPERATE = "OPERATE", "مرشّح للجراحة"
        POSTOP_FOLLOWUP = "POSTOP_FOLLOWUP", "متابعة ما بعد العملية"
        AFTER_WORKUP = "AFTER_WORKUP", "القرار بعد استكمال الفحوصات"
        NEOADJUVANT = "NEOADJUVANT", "علاج قبل الجراحة (كيماوي / إشعاعي) ثم إعادة تقييم"
        TUMOR_BOARD = "TUMOR_BOARD", "العرض على Tumor Board"
        NO_SURGERY = "NO_SURGERY", "لا يحتاج جراحة · متابعة"
        NOT_OPERABLE = "NOT_OPERABLE", "غير قابل للجراحة · علاج تلطيفي / تحويل"

    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="exams")
    doctor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                               related_name="+", verbose_name="الطبيب")
    # The visit this exam records (found or created on save: the exam sheet is the visit record)
    visit = models.ForeignKey("followups.FollowUp", on_delete=models.SET_NULL, null=True, blank=True,
                              related_name="exams", verbose_name="الزيارة")
    examined_at = models.DateTimeField(default=timezone.now, verbose_name="تاريخ الكشف")
    visit_type = models.CharField(max_length=10, choices=VisitType.choices, default=VisitType.EXAM,
                                  verbose_name="كشف / إعادة")
    findings = models.TextField(blank=True, verbose_name="الفحص السريري")
    diagnosis = models.CharField(max_length=200, blank=True, verbose_name="التشخيص وقت الكشف")
    surgical_decision = models.CharField(max_length=20, choices=SurgicalDecision.choices, blank=True,
                                         verbose_name="القرار الجراحي")
    planned_procedure = models.CharField(max_length=200, blank=True, verbose_name="العملية المقترحة")
    decision_notes = models.TextField(blank=True, verbose_name="تفاصيل القرار")
    requested_tests = models.TextField(blank=True, verbose_name="الفحوصات المطلوبة")

    class Meta:
        verbose_name = "فحص سريري"
        verbose_name_plural = "الفحوص السريرية"
        ordering = ["-examined_at"]

    def __str__(self):
        return f"{self.patient.file_number} - {timezone.localtime(self.examined_at):%Y-%m-%d}"


class HistoryPhrase(models.Model):
    """Suggestions for the free-text history boxes (complaint, chronic diseases, allergies, drugs,
    family history). Seeded with common entries; phrases the doctors type themselves join the list
    once used for two patients, and the most used come first (patients.phrases)."""

    class Field(models.TextChoices):
        PRESENT_HISTORY = "present_history", "الشكوى والتاريخ المرضي"
        CHRONIC_DISEASES = "chronic_diseases", "الأمراض المزمنة"
        ALLERGIES = "allergies", "الحساسية"
        CURRENT_MEDICATIONS = "current_medications", "الأدوية الحالية"
        FAMILY_CANCER_HISTORY = "family_cancer_history", "التاريخ العائلي"
        REQUESTED_TESTS = "requested_tests", "الفحوصات المطلوبة"
        FINDINGS = "findings", "الفحص السريري"

    field = models.CharField(max_length=30, choices=Field.choices, verbose_name="الخانة")
    text = models.CharField(max_length=120, verbose_name="العبارة")
    uses = models.PositiveIntegerField(default=0, verbose_name="مرات الاستخدام")
    is_seed = models.BooleanField(default=False, verbose_name="من القائمة الأساسية")
    is_hidden = models.BooleanField(default=False, verbose_name="مخفية من القائمة")
    # the diagnosis group it belongs to ("" = any): the sheet puts that group's phrases first once a
    # diagnosis or a template of the group is chosen (static patients/phrase_picker.js)
    category = models.CharField(max_length=20, choices=Diagnosis.Category.choices, blank=True,
                                verbose_name="المجموعة")

    class Meta:
        verbose_name = "عبارة تاريخ مرضي"
        verbose_name_plural = "قوائم التاريخ المرضي"
        ordering = ["field", "-uses", "text"]
        constraints = [models.UniqueConstraint(fields=["field", "text"], name="unique_history_phrase")]

    def __str__(self):
        return self.text
