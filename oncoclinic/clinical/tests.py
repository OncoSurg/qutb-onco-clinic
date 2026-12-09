from datetime import date, datetime, time
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from followups.models import FollowUp
from patients.models import Patient
from surgeries.models import Surgery, SurgeryType
from .models import Drug, ExamTemplate, Prescription, TumorBoardDecision


class ClinicalBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR,
                                              first_name="د. ياسر", last_name="قطب")
        cls.reception = User.objects.create_user("rec", password="x", role=User.Role.RECEPTION)
        cls.patient = Patient.objects.create(
            full_name="سامية حسن", national_id="27505051234567", birth_date=date(1975, 5, 5),
            gender="F", phone="01011112222", tumor_type="سرطان الثدي - Breast carcinoma", allergies="بنسلين",
        )

    def login(self, user):
        self.client.force_login(user)


class PrescriptionTests(ClinicalBase):
    def post_rx(self, rows, **extra):
        data = {"items-TOTAL_FORMS": str(len(rows)), "items-INITIAL_FORMS": "0",
                "diagnosis": "سرطان الثدي", "notes": "الغيار كل يومين", **extra}
        for i, (name, dose) in enumerate(rows):
            data.update({f"items-{i}-drug_name": name, f"items-{i}-dose": dose,
                         f"items-{i}-duration": "5 أيام", f"items-{i}-instructions": ""})
        return self.client.post(reverse("clinical:prescription-create", args=[self.patient.pk]), data)

    def test_doctor_writes_and_prints(self):
        self.login(self.doctor)
        augmentin = Drug.objects.get(trade_name="Augmentin")
        response = self.post_rx([(augmentin.label, "قرص كل 12 ساعة"), ("دواء غير موجود بالقائمة", "مرة يوميًا")])
        rx = Prescription.objects.get()
        self.assertRedirects(response, reverse("clinical:prescription-print", args=[rx.pk]))
        items = list(rx.items.all())
        self.assertEqual([i.drug_name for i in items], [augmentin.label, "دواء غير موجود بالقائمة"])
        self.assertEqual(items[0].drug, augmentin)   # picked from the list -> linked
        self.assertIsNone(items[1].drug)
        page = self.client.get(reverse("clinical:prescription-print", args=[rx.pk])).content.decode()
        for text in ("سامية حسن", self.patient.file_number, augmentin.label, "قرص كل 12 ساعة",
                     "د. ياسر قطب", "حساسية: بنسلين", "01021615100"):
            self.assertIn(text, page)

    def test_repeat_prefills_previous_drugs(self):
        self.login(self.doctor)
        self.post_rx([("Nolvadex 20 mg أقراص", "قرص يوميًا")])
        rx = Prescription.objects.get()
        page = self.client.get(reverse("clinical:prescription-create", args=[self.patient.pk]),
                               {"from": rx.pk}).content.decode()
        self.assertIn('value="Nolvadex 20 mg أقراص"', page)
        self.assertIn("تكرار روشتة", page)

    def test_empty_prescription_rejected(self):
        self.login(self.doctor)
        self.post_rx([("", "")])
        self.assertFalse(Prescription.objects.exists())

    def test_reception_prints_but_cannot_write(self):
        rx = Prescription.objects.create(patient=self.patient, doctor=self.doctor)
        self.login(self.reception)
        self.assertEqual(self.client.get(reverse("clinical:prescription-print", args=[rx.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("clinical:prescription-create", args=[self.patient.pk])).status_code, 403)
        overview = self.client.get(reverse("patients:detail", args=[self.patient.pk])).content.decode()
        self.assertIn("عرض وطباعة", overview)


class ExamSheetOncologyTests(ClinicalBase):
    def test_structured_oncology_data_and_templates(self):
        self.login(self.doctor)
        page = self.client.get(reverse("patients:detail", args=[self.patient.pk])).content.decode()
        self.assertIn("كشف الثدي", page)            # template picker
        self.assertIn('id="exam-templates"', page)
        self.assertTrue(ExamTemplate.objects.filter(name="كشف الغدة الدرقية").exists())

        self.client.post(reverse("patients:exam-save", args=[self.patient.pk]), {
            "present_history": "x", "findings": "", "tumor_type": self.patient.tumor_type, "tumor_stage": "IIB",
            "tnm_basis": "p", "tnm_t": "T2", "tnm_n": "N1", "tnm_m": "M0",
            "histology": "Invasive ductal carcinoma (NST)", "grade": "G2",
            "er_status": "POS", "pr_status": "POS", "her2_status": "NEG", "ki67": "20", "pathology_ref": "P-123",
        })
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.tnm, "pT2N1M0")
        self.assertEqual(self.patient.receptors, "ER إيجابي · PR إيجابي · HER2 سلبي · Ki-67 20%")
        self.assertEqual(self.patient.grade, "G2")

    def test_tumor_board_is_part_of_the_treatment_decision(self):
        """Recorded on the exam sheet: it becomes the current decision when none (or «Tumor Board
        pending») was chosen, and a doctor's own choice is kept."""
        url = reverse("patients:exam-save", args=[self.patient.pk])
        data = {"tb_meeting_date": "2026-09-20", "tb_plan": "NEOADJUVANT", "tb_decision": "4 جرعات AC ثم إعادة تقييم",
                "tb_attendees": "جراحة، أورام، أشعة", "surgical_decision": "TUMOR_BOARD"}
        self.login(self.reception)
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.login(self.doctor)
        self.client.post(url, data)
        tb = TumorBoardDecision.objects.get()
        self.assertEqual((tb.plan, tb.recorded_by), ("NEOADJUVANT", self.doctor))
        current = self.patient.current_decision
        self.assertEqual(current.surgical_decision, "NEOADJUVANT")
        self.assertIn("Tumor Board: 4 جرعات AC", current.decision_notes)
        page = self.client.get(reverse("patients:detail", args=[self.patient.pk])).content.decode()
        self.assertIn("4 جرعات AC ثم إعادة تقييم", page)
        self.assertNotIn("قرارات Tumor Board</h2>", page)          # no separate step any more
        # the doctor's explicit decision wins over the board's plan
        self.client.post(url, {"tb_plan": "SURGERY", "tb_decision": "جراحة", "surgical_decision": "NO_SURGERY"})
        self.assertEqual(self.patient.current_decision.surgical_decision, "NO_SURGERY")
        # a plan without the decision text is refused
        self.client.post(url, {"tb_plan": "PALLIATIVE"})
        self.assertEqual(TumorBoardDecision.objects.count(), 2)


class ConsentAndPlanTests(ClinicalBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        stype = SurgeryType.objects.create(name="استئصال الثدي", default_price=Decimal("1000"))
        # 2026-10-13 is a Tuesday: +10 days = Friday 23rd -> moved to Saturday 24th
        cls.surgery = Surgery.objects.create(
            patient=cls.patient, surgery_type=stype, lead_surgeon=cls.doctor,
            date=timezone.make_aware(datetime.combine(date(2026, 10, 13), time(9, 0))),
            anesthesia_type="GENERAL", duration_minutes=120, anesthesiologist="د. سامي",
        )

    def test_consent_print_and_signature(self):
        from datetime import timedelta
        # the unsigned-consent warning is for an upcoming operation (the fixed date above is past now)
        self.surgery.date = timezone.now() + timedelta(days=7)
        self.surgery.save(update_fields=["date"])
        self.login(self.reception)
        detail = self.client.get(reverse("surgeries:detail", args=[self.surgery.pk])).content.decode()
        self.assertIn("لم يُسجَّل توقيع المريض على إقرار الموافقة", detail)
        url = reverse("surgeries:consent", args=[self.surgery.pk])
        page = self.client.get(url).content.decode()
        for text in ("إقرار بالموافقة على إجراء عملية جراحية", "سامية حسن", self.patient.national_id,
                     "استئصال الثدي", "د. سامي", "النزيف"):
            self.assertIn(text, page)
        self.client.post(url, {"consent_risks": "النزيف والعدوى", "consent_witness": "أحمد علي", "signed": "on"})
        self.surgery.refresh_from_db()
        self.assertIsNotNone(self.surgery.consent_signed_at)
        self.assertEqual((self.surgery.consent_witness, self.surgery.consent_recorded_by),
                         ("أحمد علي", self.reception))

    def test_follow_up_plan(self):
        url = reverse("followups:plan", args=[self.surgery.pk])
        data = {"protocol": "3m1y", "wound_check": "on", "at": "10:00", "doctor": self.doctor.pk,
                "tests": "دلالات أورام", "action": "create"}
        self.login(self.reception)
        self.assertEqual(self.client.post(url, data).status_code, 403)

        self.login(self.doctor)
        preview = self.client.get(url).content.decode()
        self.assertIn("المواعيد المقترحة", preview)
        self.client.post(url, data)
        visits = list(FollowUp.objects.filter(related_surgery=self.surgery).order_by("scheduled_at"))
        dates = [timezone.localtime(v.scheduled_at).date() for v in visits]
        self.assertEqual(dates, [date(2026, 10, 24), date(2027, 1, 13), date(2027, 4, 13),
                                 date(2027, 7, 13), date(2027, 10, 13)])
        self.assertEqual(visits[0].requested_tests, "")          # wound check: no tests
        self.assertEqual(visits[1].requested_tests, "دلالات أورام")
        self.assertIn("متابعة بعد 3 شهور", visits[1].visit_notes)

        self.client.post(url, data)  # running it again books nothing twice
        self.assertEqual(FollowUp.objects.filter(related_surgery=self.surgery).count(), 5)


class EnglishScreensTests(TestCase):
    """«EN / ع»: each user's own language; the exam sheet, labs and prescription in English."""

    def test_switch_and_english_pages(self):
        doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR)
        reception = User.objects.create_user("rec", password="x", role=User.Role.RECEPTION)
        patient = Patient.objects.create(full_name="مريضة", tumor_type="سرطان الثدي - Breast carcinoma",
                                         tumor_side="LEFT")
        sheet = reverse("patients:detail", args=[patient.pk]) + "?tab=exam"
        self.client.force_login(doctor)
        arabic = self.client.get(sheet).content.decode()
        self.assertIn('dir="rtl"', arabic)
        self.assertIn("التاريخ المرضي", arabic)
        back = self.client.post(reverse("switch-language"), {"next": sheet})
        self.assertRedirects(back, sheet, fetch_redirect_response=False)
        doctor.refresh_from_db()
        self.assertEqual(doctor.language, "en")
        english = self.client.get(sheet).content.decode()
        for text in ('dir="ltr"', "Exam sheet", "History", "Clinical examination", "Surgical decision",
                     "Labs &amp; imaging", "Save &amp; exit", "Side", "Breast carcinoma"):
            self.assertIn(text, english)
        self.assertNotIn("حفظ وخروج", english)
        rx = Prescription.objects.create(patient=patient, doctor=doctor, diagnosis=patient.tumor_type)
        printed = self.client.get(reverse("clinical:prescription-print", args=[rx.pk])).content.decode()
        self.assertIn("Doctor&#x27;s signature", printed)
        self.assertIn("Breast carcinoma", printed)
        # reception, signed in at the same time, stays Arabic
        self.client.force_login(reception)
        self.assertIn('dir="rtl"', self.client.get(reverse("patients:detail", args=[patient.pk])).content.decode())
        # and back to Arabic
        self.client.force_login(doctor)
        self.client.post(reverse("switch-language"))
        doctor.refresh_from_db()
        self.assertEqual(doctor.language, "ar")

    def test_day_page_patients_and_registration_in_english(self):
        """Phase 2: the day page, the patient list, registration and booking for an English user."""
        doctor = User.objects.create_user("doc2", password="x", role=User.Role.DOCTOR, language="en",
                                          is_superuser=True)
        self.client.force_login(doctor)
        day = self.client.get(reverse("dashboard-home")).content.decode()
        for text in ("Register new patient", "Today&#x27;s patients", "Week", "Month"):
            self.assertIn(text, day)
        self.assertNotIn("تسجيل مريض جديد", day)
        listing = self.client.get(reverse("patients:list")).content.decode()
        self.assertIn("Search all patients", listing)
        self.assertNotIn("ملف في العيادة", listing)
        form = self.client.get(reverse("patients:create")).content.decode()
        self.assertIn("Register patient", form)
        self.assertNotIn("تسجيل المريض", form)
        booking = self.client.get(reverse("followups:create")).content.decode()
        self.assertIn("Book a new appointment", booking)
        saved = self.client.post(reverse("patients:create"), {"full_name": "مريض جديد", "first_visit": ""}, follow=True)
        self.assertContains(saved, "registered · file")

    def test_surgeries_and_invoices_in_english(self):
        """Phase 3: surgery list / form and invoice list / form for an English user."""
        doctor = User.objects.create_user("doc3", password="x", role=User.Role.DOCTOR, language="en",
                                          is_superuser=True)
        self.client.force_login(doctor)
        surgeries = self.client.get(reverse("surgeries:list")).content.decode()
        self.assertIn("Record surgery", surgeries)
        self.assertNotIn("تسجيل عملية", surgeries)
        form = self.client.get(reverse("surgeries:create")).content.decode()
        self.assertIn("Surgical team", form)
        invoices = self.client.get(reverse("billing:list")).content.decode()
        self.assertIn("Financial report", invoices)
        self.assertNotIn("التقرير المالي", invoices)
        new = self.client.get(reverse("billing:create")).content.decode()
        self.assertIn("Invoice total", new)

    def test_accounts_statistics_and_excel_in_english(self):
        """Last phase: financial report, statistics and their Excel files follow the user's language."""
        from io import BytesIO
        from openpyxl import load_workbook
        doctor = User.objects.create_user("doc4", password="x", role=User.Role.ADMIN, language="en")
        self.client.force_login(doctor)
        report = self.client.get(reverse("billing:report")).content.decode()
        self.assertIn("Net profit", report)
        self.assertNotIn("صافي الربح", report)
        stats = self.client.get(reverse("statistics")).content.decode()
        self.assertIn("Clinic rates", stats)
        book = load_workbook(BytesIO(self.client.get(reverse("billing:report-excel")).content))
        self.assertIn("Summary", book.sheetnames)
        self.assertFalse(book["Summary"].sheet_view.rightToLeft)
        book = load_workbook(BytesIO(self.client.get(reverse("statistics-excel")).content))
        self.assertIn("Summary", book.sheetnames)
        # Arabic users keep Arabic, right-to-left sheets
        doctor.language = "ar"
        doctor.save()
        book = load_workbook(BytesIO(self.client.get(reverse("billing:report-excel")).content))
        self.assertIn("الملخص", book.sheetnames)


class TemplateChoicesMigrationTests(TestCase):
    """0006 turns the seeded «…» blanks into answer slots, but never touches a text the doctor edited."""

    @staticmethod
    def module(name):
        import importlib
        return importlib.import_module("clinical.migrations." + name)

    def seed_texts(self, name):
        rows = self.module("0002_seed_drugs_and_templates").TEMPLATES
        return next((h, f) for n, _c, _o, h, f in rows if n == name)

    def run_update(self):
        from django.apps import apps
        self.module("0006_template_choices").update(apps, None)

    def test_seeded_text_gets_choices(self):
        history, findings = self.seed_texts("كشف الثدي")
        ExamTemplate.objects.update_or_create(name="كشف الثدي", defaults={
            "category": "BREAST", "history_text": history, "findings_text": findings})
        self.run_update()
        tpl = ExamTemplate.objects.get(name="كشف الثدي")
        self.assertIn("[يمين|شمال|الجهتين]", tpl.history_text)
        self.assertNotIn("الجهة: …", tpl.history_text)
        self.assertNotEqual(tpl.findings_text, findings)
        # a duration is a number + unit, a size is typed (never «نعم» / a bare unit)
        self.assertIn("[#أيام|أسابيع|شهور|سنين]", tpl.history_text)
        self.assertIn("حجم الكتلة: [_] سم", tpl.findings_text)

    def test_value_slots_are_typed_only(self):
        """«…» is a yes/no question: never in front of a unit or on a value line."""
        import re
        new = self.module("0006_template_choices").NEW
        units = re.compile(r"… *(سم|مم|مل|كجم|سنة|°م|/د)")
        value_lines = ("الموقع: …", "الأشعة: …", "CRP: …", "الشكوى الحالية: …", "الأيام بعد العملية: …",
                       "الساعة …", "على بعد …", "HbA1c: …", "عدد الفتحات: …")
        for name, (history, findings) in new.items():
            for text in (history, findings):
                self.assertIsNone(units.search(text), name)
                self.assertNotIn("[أيام|", text, name)  # durations carry a number
                for line in value_lines:
                    self.assertNotIn(line, text, name)

    def test_reverse_restores_the_seed_only_where_unchanged(self):
        mig = self.module("0006_template_choices")
        history, findings = self.seed_texts("كشف الثدي")
        ExamTemplate.objects.update_or_create(name="كشف الثدي", defaults={
            "category": "BREAST", "history_text": history, "findings_text": findings})
        new_history, new_findings = mig.NEW["كشف الغدة الدرقية"]
        ExamTemplate.objects.update_or_create(name="كشف الغدة الدرقية", defaults={
            "category": "ENDOCRINE", "history_text": "نص الدكتور", "findings_text": new_findings})
        from django.apps import apps
        mig.update(apps, None)
        mig.restore(apps, None)
        breast = ExamTemplate.objects.get(name="كشف الثدي")
        self.assertEqual((breast.history_text, breast.findings_text), (history, findings))
        thyroid = ExamTemplate.objects.get(name="كشف الغدة الدرقية")
        self.assertEqual((thyroid.history_text, thyroid.findings_text), ("نص الدكتور", new_findings))

    def test_every_seed_has_new_texts(self):
        new = self.module("0006_template_choices").NEW
        for mod in ("0002_seed_drugs_and_templates", "0004_general_surgery_templates"):
            for name, *_rest in self.module(mod).TEMPLATES:
                self.assertIn(name, new)

    def test_edited_text_is_kept(self):
        history, findings = self.seed_texts("كشف الغدة الدرقية")
        ExamTemplate.objects.update_or_create(name="كشف الغدة الدرقية", defaults={
            "category": "ENDOCRINE", "history_text": "نص الدكتور", "findings_text": findings})
        self.run_update()
        tpl = ExamTemplate.objects.get(name="كشف الغدة الدرقية")
        self.assertEqual(tpl.history_text, "نص الدكتور")
        self.assertEqual(tpl.findings_text, findings)
