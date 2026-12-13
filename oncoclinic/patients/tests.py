from datetime import date, timedelta
from unittest import mock

from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from billing.models import Invoice, InvoiceItem
from .models import ClinicalExam, Patient, next_file_number


def make_patient(n, **extra):
    data = dict(full_name=f"مريض {n}", national_id=f"2900101{n:07d}",
                birth_date=date(1990, 1, 1), gender="M", phone=f"0100000{n:04d}")
    return Patient.objects.create(**{**data, **extra})


class FileNumberTests(TestCase):
    def test_year_month_serial(self):
        today = timezone.localdate()
        first, second = make_patient(1), make_patient(2)
        self.assertEqual(first.file_number, f"{today.year % 100:02d}-{today.month}-0001")
        self.assertEqual(second.file_number, f"{today.year % 100:02d}-{today.month}-0002")

    def test_serial_restarts_each_month_and_year(self):
        make_patient(1, file_number="26-9-0041")
        self.assertEqual(next_file_number(on=date(2026, 9, 30)), "26-9-0042")
        self.assertEqual(next_file_number(on=date(2026, 10, 1)), "26-10-0001")
        self.assertEqual(next_file_number(on=date(2027, 1, 1)), "27-1-0001")

    def test_january_not_confused_with_october(self):
        make_patient(1, file_number="26-10-0050")
        self.assertEqual(next_file_number(on=date(2026, 1, 5)), "26-1-0001")
        make_patient(2, file_number="26-1-0003")
        self.assertEqual(next_file_number(on=date(2026, 10, 5)), "26-10-0051")

    def test_serial_beyond_9999(self):
        make_patient(1, file_number="26-9-9999")
        make_patient(2, file_number="26-9-10000")
        self.assertEqual(next_file_number(on=date(2026, 9, 1)), "26-9-10001")

    def test_number_taken_meanwhile_takes_the_next_one(self):
        # Another receptionist saved the same number between our check and our save
        make_patient(1, file_number="26-9-0001")
        with mock.patch("patients.models.next_file_number", side_effect=["26-9-0001", "26-9-0002"]):
            p = make_patient(2)
        self.assertEqual(p.file_number, "26-9-0002")

    def test_duplicate_national_id_still_rejected(self):
        make_patient(1)
        with self.assertRaises(IntegrityError):
            Patient.objects.create(full_name="x", national_id=Patient.objects.get().national_id,
                                   birth_date=date(1990, 1, 1), gender="M", phone="0100")


class FileNumberDisplayTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user("adm", password="x", role=User.Role.ADMIN)
        cls.patient = make_patient(7, file_number="26-9-0007")
        cls.october = make_patient(8, file_number="26-10-0012")
        inv = Invoice.objects.create(patient=cls.patient)
        InvoiceItem.objects.create(invoice=inv, item_type="CONSULTATION", description="كشف", unit_price=300)

    def setUp(self):
        self.client.force_login(self.admin)

    def test_search_with_or_without_dashes(self):
        for url in (reverse("patients:list"), reverse("billing:list") + "?status=all"):
            for q in ("2690007", "26-9-0007", "0007"):
                with self.subTest(url=url, q=q):
                    self.assertIn("مريض 7", self.client.get(url, {"q": q}).content.decode())
        page = self.client.get(reverse("patients:list"), {"q": "26100012"}).content.decode()
        self.assertIn("مريض 8", page)

    def test_separate_columns_in_tables(self):
        for url in (reverse("patients:list"), reverse("billing:list") + "?status=all"):
            with self.subTest(url=url):
                page = self.client.get(url).content.decode()
                self.assertIn("<th>رقم الملف</th>", page)
                self.assertIn("<th>التليفون</th>", page)
                # each value alone in its own cell, displayed left to right (class "num")
                self.assertRegex(page, r'<td class="num[^"]*">26-9-0007</td>')
                self.assertRegex(page, r'<td class="num[^"]*">01000000007</td>')

    def test_register_page_shows_next_number(self):
        page = self.client.get(reverse("patients:create")).content.decode()
        self.assertIn(next_file_number(), page)


class ExamSheetAndLabsTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        import tempfile
        from django.test import override_settings
        cls.media = tempfile.TemporaryDirectory()
        cls.media_override = override_settings(MEDIA_ROOT=cls.media.name)
        cls.media_override.enable()

    @classmethod
    def tearDownClass(cls):
        cls.media_override.disable()
        cls.media.cleanup()
        super().tearDownClass()

    @classmethod
    def setUpTestData(cls):
        cls.doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR, first_name="د. أحمد")
        cls.reception = User.objects.create_user("rec", password="x", role=User.Role.RECEPTION)
        cls.patient = make_patient(1, allergies="بنسلين")

    @staticmethod
    def image(name="scan.jpg"):
        from django.core.files.uploadedfile import SimpleUploadedFile
        return SimpleUploadedFile(name, b"\xff\xd8\xff fake jpeg", content_type="image/jpeg")

    def detail(self, **params):
        return self.client.get(reverse("patients:detail", args=[self.patient.pk]), params).content.decode()

    def test_doctor_opens_on_exam_sheet(self):
        self.client.force_login(self.doctor)
        page = self.detail()
        for text in ("ورقة الكشف", "التاريخ المرضي", "الفحص السريري", "التحاليل والأشعات", "حساسية: بنسلين"):
            self.assertIn(text, page)
        self.assertIn('class="dx-picker"', page)                 # searchable diagnosis list, grouped
        for text in ('"group": "الثدي"', "سرطان الثدي - Breast carcinoma",
                     '"group": "الفتق وجدار البطن والصفن"', "فتق إربي - Inguinal hernia"):
            self.assertIn(text, page)

    def test_reception_has_no_exam_sheet(self):
        self.client.force_login(self.reception)
        self.assertNotIn("ورقة الكشف", self.detail())
        response = self.client.post(reverse("patients:exam-save", args=[self.patient.pk]), {"findings": "x"})
        self.assertEqual(response.status_code, 403)

    def test_save_exam_sheet(self):
        from .models import ClinicalExam, Diagnosis
        self.client.force_login(self.doctor)
        url = reverse("patients:exam-save", args=[self.patient.pk])
        self.client.post(url, {"present_history": "كتلة بالثدي الأيمن منذ 3 شهور",
                               "findings": "كتلة 3 سم بالربع العلوي الخارجي", "tumor_type": "سرطان الثدي - Breast carcinoma",
                               "tumor_stage": "IIA"})
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.present_history, "كتلة بالثدي الأيمن منذ 3 شهور")
        self.assertEqual(self.patient.tumor_type, "سرطان الثدي - Breast carcinoma")
        exam = ClinicalExam.objects.get()
        self.assertEqual((exam.doctor, exam.diagnosis), (self.doctor, "سرطان الثدي - Breast carcinoma"))

        # second visit: history edited, a new exam entry, a diagnosis missing from the list
        self.client.post(url, {"present_history": "بعد العملية", "findings": "الجرح ملتئم",
                               "tumor_type": "ورم حميد نادر - Rare benign tumor"})
        self.patient.refresh_from_db()
        self.assertEqual(ClinicalExam.objects.count(), 2)
        self.assertEqual(self.patient.tumor_type, "ورم حميد نادر - Rare benign tumor")
        self.assertTrue(Diagnosis.objects.filter(name="ورم حميد نادر - Rare benign tumor").exists())
        self.assertIn("الجرح ملتئم", self.detail())  # previous exams listed

    def test_reception_uploads_during_registration(self):
        self.client.force_login(self.reception)
        response = self.client.post(reverse("patients:create"), {
            "full_name": "مريضة جديدة", "national_id": "29505051234567", "birth_date": "1995-05-05",
            "gender": "F", "phone": "01122334455", "current_status": "UNDER_EVALUATION",
            "tumor_type": "عقدة بالغدة الدرقية - Thyroid nodule",
            "upload_files": [self.image("cbc.jpg"), self.image("us.jpg")],
            "upload_type": "LAB", "upload_source": "CLINIC",
        })
        self.assertEqual(response.status_code, 302)
        created = Patient.objects.get(full_name="مريضة جديدة")
        self.assertIsNone(created.national_id)     # no ID card at reception's registration (edit form only)
        self.assertEqual(created.attachments.count(), 2)
        self.assertEqual(created.tumor_type, "")  # the diagnosis is the doctor's (exam sheet), not reception's

    def test_upload_from_whatsapp_and_reject_bad_files(self):
        self.client.force_login(self.reception)
        url = reverse("patients:attachment-upload", args=[self.patient.pk])
        self.client.post(url, {"files": [self.image("wa-1.jpg"), self.image("wa-2.jpg")], "attachment_type": "RADIOLOGY",
                               "source": "WHATSAPP", "test_date": "2026-09-20", "back_tab": "attachments"})
        items = list(self.patient.attachments.order_by("id"))
        self.assertEqual(len(items), 2)
        self.assertTrue(all(a.source == "WHATSAPP" and a.attachment_type == "RADIOLOGY" for a in items))
        self.assertEqual(items[0].title, "أشعة 2026-09-20 (1)")

        from django.core.files.uploadedfile import SimpleUploadedFile
        self.client.post(url, {"files": [SimpleUploadedFile("virus.exe", b"MZ")], "attachment_type": "LAB",
                               "source": "CLINIC"})
        self.assertEqual(self.patient.attachments.count(), 2)

    def test_whatsapp_request_link(self):
        self.client.force_login(self.doctor)
        self.assertIn("https://wa.me/201000000001?text=", self.detail())


class QuickRegistrationTests(TestCase):
    """Name only is enough; age instead of birth date; visit date (possibly an old paper file) and type."""

    @classmethod
    def setUpTestData(cls):
        cls.doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR, first_name="د. ياسر")
        cls.reception = User.objects.create_user("rec", password="x", role=User.Role.RECEPTION)

    def register(self, **data):
        self.client.force_login(self.reception)
        data.setdefault("current_status", "UNDER_EVALUATION")
        return self.client.post(reverse("patients:create"), data)

    def test_name_only_is_enough_and_many_patients_without_national_id(self):
        for name in ("مريض بدون بيانات", "شخص تاني"):
            response = self.register(full_name=name, first_visit="")
            self.assertEqual(response.status_code, 302, response.content.decode()[:300])
        p = Patient.objects.get(full_name="مريض بدون بيانات")
        self.assertEqual((p.national_id, p.birth_date, p.phone, p.gender), (None, None, "", ""))
        self.assertEqual(p.registered_on, timezone.localdate())
        self.assertFalse(p.followups.exists())  # "بدون زيارة"
        page = self.client.get(reverse("patients:detail", args=[p.pk])).content.decode()
        self.assertNotIn("None", page)
        self.assertEqual(self.client.get(reverse("patients:list")).status_code, 200)

    def test_age_becomes_first_of_january(self):
        self.register(full_name="مريضة بالسن", age="45", gender="F")
        p = Patient.objects.get(full_name="مريضة بالسن")
        self.assertEqual(p.birth_date, date(timezone.localdate().year - 45, 1, 1))
        self.assertEqual(p.age, 45)

    def test_editing_keeps_exact_birth_date_unless_age_changes(self):
        p = make_patient(1, birth_date=date(1985, 3, 15), registered_on=date(2026, 9, 1))
        self.client.force_login(self.reception)
        url = reverse("patients:update", args=[p.pk])
        base = {"full_name": p.full_name, "phone": p.phone, "current_status": p.current_status,
                "registered_on": "2026-09-01"}
        self.client.post(url, {**base, "age": "41"})           # unchanged age (41 on 2026-09-01)
        p.refresh_from_db()
        self.assertEqual(p.birth_date, date(1985, 3, 15))
        self.client.post(url, {**base, "age": "50"})
        p.refresh_from_db()
        self.assertEqual(p.birth_date, date(1976, 1, 1))

    def test_old_paper_file_gets_its_own_date_file_number_and_completed_visit(self):
        response = self.register(full_name="مريض ملف قديم", age="60", visit_at="2024-03-10T10:00", first_visit="REVISIT")
        self.assertEqual(response.status_code, 302)
        p = Patient.objects.get(full_name="مريض ملف قديم")
        self.assertEqual(p.file_number, "24-3-0001")
        self.assertEqual(p.birth_date, date(1964, 1, 1))       # age at the visit, not today
        visit = p.followups.get()
        self.assertEqual((visit.visit_type, visit.status), ("REVISIT", "COMPLETED"))
        self.assertEqual(timezone.localtime(visit.scheduled_at).date(), date(2024, 3, 10))
        self.assertEqual(visit.doctor, self.doctor)
        page = self.client.get(reverse("patients:detail", args=[p.pk])).content.decode()
        self.assertIn("أُدخل على البرنامج", page)

    def test_now_waits_for_the_doctor_later_is_a_booking(self):
        self.register(full_name="مريض النهارده", first_visit="EXAM", complaint_area="ANAL")
        p = Patient.objects.get(full_name="مريض النهارده")
        visit = p.followups.get()
        self.assertEqual((visit.visit_type, visit.status, p.complaint_area), ("EXAM", "CHECKED_IN", "ANAL"))
        later = timezone.localtime() + timezone.timedelta(days=3)
        self.register(full_name="مريض بكرة", first_visit="REVISIT", visit_at=later.strftime("%Y-%m-%dT%H:%M"))
        p = Patient.objects.get(full_name="مريض بكرة")
        visit = p.followups.get()
        self.assertEqual((visit.visit_type, visit.status), ("REVISIT", "SCHEDULED"))
        self.assertEqual(p.registered_on, timezone.localdate())          # the file opens now

    def test_doctor_records_an_old_exam_with_its_date_and_type(self):
        from .models import ClinicalExam
        p = make_patient(2)
        self.client.force_login(self.doctor)
        form_page = self.client.get(reverse("patients:detail", args=[p.pk])).content.decode()
        self.assertIn("كشف / إعادة", form_page)
        self.client.post(reverse("patients:exam-save", args=[p.pk]), {
            "findings": "كتلة بالثدي", "examined_on": "2025-11-02", "visit_type": "EXAM"})
        self.client.post(reverse("patients:exam-save", args=[p.pk]), {"findings": "متابعة"})  # defaults
        old, new = ClinicalExam.objects.order_by("examined_at")
        self.assertEqual((timezone.localtime(old.examined_at).date(), old.visit_type), (date(2025, 11, 2), "EXAM"))
        self.assertEqual((timezone.localtime(new.examined_at).date(), new.visit_type), (timezone.localdate(), "REVISIT"))

    def test_statistics_count_the_file_date(self):
        from billing.reports import parse_period
        from dashboard.stats import build_stats
        self.register(full_name="مريض قديم للإحصاء", visit_at="2025-05-20T10:00", first_visit="")
        self.register(full_name="مريض بلا سن", first_visit="")
        old = build_stats(parse_period({"period": "month", "month": "2025-05"}))
        self.assertEqual(old["summary"]["patients_new"], 1)
        now = build_stats(parse_period({"period": "all"}))
        self.assertIn("غير محدد", [r["label"] for r in now["patients"]["by_age"]])


class SurgicalDecisionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from decimal import Decimal
        from surgeries.models import SurgeryType
        cls.doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR, first_name="د. ياسر")
        cls.accountant = User.objects.create_user("acc", password="x", role=User.Role.ACCOUNTANT)
        cls.stype = SurgeryType.objects.create(name="استئصال ورم بالثدي", default_price=Decimal("20000"))
        cls.patient = make_patient(1)

    def save_exam(self, **data):
        self.client.force_login(self.doctor)
        return self.client.post(reverse("patients:exam-save", args=[self.patient.pk]), data)

    def test_decision_saved_shown_and_links_to_surgery_registration(self):
        self.save_exam(findings="كتلة 3 سم", surgical_decision="OPERATE",
                       planned_procedure="استئصال ورم بالثدي", decision_notes="بعد أشعة مقطعية")
        decision = self.patient.current_decision
        self.assertEqual((decision.surgical_decision, decision.planned_procedure), ("OPERATE", "استئصال ورم بالثدي"))
        page = self.client.get(reverse("patients:detail", args=[self.patient.pk])).content.decode()
        self.assertIn("مرشّح للجراحة", page)
        link = reverse("surgeries:create") + f"?patient={self.patient.pk}&amp;type={self.stype.pk}"
        self.assertIn(link, page)
        form = self.client.get(reverse("surgeries:create"), {"patient": self.patient.pk, "type": self.stype.pk})
        self.assertEqual(form.context["form"].initial["surgery_type"], str(self.stype.pk))
        # carried forward on the next exam until changed
        self.assertEqual(self.client.get(reverse("patients:detail", args=[self.patient.pk])).context["exam_form"]
                         .initial["surgical_decision"], "OPERATE")

    def test_decision_alone_is_recorded_and_latest_wins(self):
        self.save_exam(surgical_decision="AFTER_WORKUP")         # no clinical findings written
        self.save_exam(findings="الأشعة وصلت", surgical_decision="NEOADJUVANT")
        self.assertEqual(self.patient.exams.count(), 2)
        self.assertEqual(self.patient.current_decision.surgical_decision, "NEOADJUVANT")

    def test_accountant_does_not_see_the_decision(self):
        self.save_exam(surgical_decision="OPERATE")
        self.client.force_login(self.accountant)
        page = self.client.get(reverse("patients:detail", args=[self.patient.pk])).content.decode()
        self.assertNotIn("القرار الجراحي", page)


class VisitFeeTests(TestCase):
    """The consultation fee entered at registration (or «تحصيل الكشف» on a visit) is today's revenue."""

    @classmethod
    def setUpTestData(cls):
        from decimal import Decimal
        from billing.models import ConsultationPrice
        cls.doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR)
        cls.reception = User.objects.create_user("rec", password="x", role=User.Role.RECEPTION)
        cls.admin = User.objects.create_user("boss", password="x", role=User.Role.ADMIN)
        ConsultationPrice.objects.create(consultation_type="INITIAL", price=Decimal("400"))
        ConsultationPrice.objects.create(consultation_type="FOLLOWUP", price=Decimal("200"))

    def register(self, user=None, **data):
        self.client.force_login(user or self.reception)
        data.setdefault("current_status", "UNDER_EVALUATION")
        data.setdefault("fee_method", "CASH")
        self.client.post(reverse("patients:create"), data)
        return Patient.objects.get(full_name=data["full_name"])

    def collected_today(self):
        from billing.reports import build_report, parse_period
        return build_report(parse_period({"period": "day"}))["summary"]["collected"]

    def test_fee_collected_at_registration_is_todays_revenue(self):
        self.client.force_login(self.reception)
        page = self.client.get(reverse("patients:create"))
        self.assertIn('data-prices', page.content.decode())
        p = self.register(full_name="مريض بكشف", first_visit="EXAM", visit_fee="400", fee_collected="on")
        invoice = p.invoices.get()
        self.assertEqual((invoice.total_amount, invoice.payment_status), (400, "PAID"))
        self.assertEqual(invoice.related_followup, p.followups.get())
        self.assertEqual(invoice.items.get().item_type, "CONSULTATION")
        self.assertEqual(self.collected_today(), 400)
        # the paid fee shows when the invoices page opens (default tab: all), with the day's total
        self.client.force_login(self.admin)
        listing = self.client.get(reverse("billing:list")).content.decode()
        self.assertIn(invoice.invoice_number, listing)
        self.assertIn("مريض بكشف", listing)

    def test_unpaid_fee_is_an_open_invoice_and_old_files_are_not_charged(self):
        p = self.register(full_name="مريض لسه مادفعش", first_visit="REVISIT", visit_fee="200")
        self.assertEqual(p.invoices.get().payment_status, "UNPAID")
        self.assertEqual(self.collected_today(), 0)
        old = self.register(full_name="ملف قديم", first_visit="EXAM", visit_fee="400", fee_collected="on",
                            visit_at="2024-01-15T10:00")
        self.assertFalse(old.invoices.exists())
        free = self.register(full_name="كشف مجاني", first_visit="EXAM", visit_fee="0", fee_collected="on")
        self.assertFalse(free.invoices.exists())

    def test_doctor_registering_has_no_fee_fields(self):
        p = self.register(self.doctor, full_name="مريض الدكتور", first_visit="EXAM", visit_fee="400", fee_collected="on")
        self.assertFalse(p.invoices.exists())

    def test_charge_button_on_a_returning_visit(self):
        from followups.models import FollowUp
        p = make_patient(5)
        visit = FollowUp.objects.create(patient=p, doctor=self.doctor, scheduled_at=timezone.now(),
                                        status="CHECKED_IN", visit_type="REVISIT")
        self.client.force_login(self.reception)
        home = self.client.get(reverse("dashboard-home")).content.decode()
        self.assertIn(reverse("billing:visit-charge", args=[visit.pk]), home)
        self.assertIn("تحصيل إعادة", home)
        url = reverse("billing:visit-charge", args=[visit.pk])
        self.client.post(url, {"next": "/"})
        self.client.post(url, {"next": "/"})   # a second click never charges twice
        invoice = p.invoices.get()
        self.assertEqual((invoice.total_amount, invoice.payment_status), (200, "PAID"))
        self.assertIn("الكشف اتحصّل", self.client.get(reverse("dashboard-home")).content.decode())
        self.client.force_login(self.doctor)   # the doctor role doesn't take payments
        self.assertEqual(self.client.post(url).status_code, 403)


class GeneralSurgeryCaseTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR)
        cls.patient = make_patient(1, tumor_type="فتق إربي - Inguinal hernia", is_general_surgery=True)

    def test_oncology_parts_hidden_for_a_general_surgery_case(self):
        self.client.force_login(self.doctor)
        url = reverse("patients:detail", args=[self.patient.pk])
        overview = self.client.get(url, {"tab": "overview"}).content.decode()
        self.assertIn("جراحة عامة", overview)
        for onco in ("TNM", "العلاج الأورامي المُعطى", "طبيب الأورام المعالج"):
            self.assertNotIn(onco, overview)
        sheet = self.client.get(url, {"tab": "exam"}).content.decode()
        self.assertIn('class="onco" data-onco hidden', sheet)          # TNM / receptors block
        self.assertIn('"gs": true', sheet)                             # diagnosis groups tell the page
        self.assertIn('<optgroup data-gs="1" label="جراحة عامة">', sheet)
        self.assertIn("كشف فتق إربي / فخذي", sheet)                    # general-surgery exam templates

    def test_exam_sheet_switches_the_case_type(self):
        self.client.force_login(self.doctor)
        self.client.post(reverse("patients:exam-save", args=[self.patient.pk]),
                         {"tumor_type": "سرطان الثدي - Breast carcinoma"})   # box left unticked
        self.patient.refresh_from_db()
        self.assertFalse(self.patient.is_general_surgery)
        page = self.client.get(reverse("patients:detail", args=[self.patient.pk]), {"tab": "overview"}).content.decode()
        self.assertIn("TNM", page)


class BookNewPatientTests(TestCase):
    """A first-time caller is booked from the appointment page (name + phone), no separate registration."""

    @classmethod
    def setUpTestData(cls):
        cls.doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR)
        cls.reception = User.objects.create_user("rec", password="x", role=User.Role.RECEPTION)

    def book(self, **data):
        self.client.force_login(self.reception)
        when = timezone.localtime() + timezone.timedelta(days=2)
        data = {"doctor": self.doctor.pk, "scheduled_at": when.strftime("%Y-%m-%dT%H:%M"),
                "status": "SCHEDULED", **data}
        return self.client.post(reverse("followups:create"), data)

    def test_new_patient_is_opened_with_the_booking(self):
        response = self.book(new_patient_name="متصل جديد", new_patient_phone="01122223333")
        self.assertEqual(response.status_code, 302)
        p = Patient.objects.get(full_name="متصل جديد")
        self.assertEqual((p.phone, p.registered_by), ("01122223333", self.reception))
        visit = p.followups.get()
        self.assertEqual((visit.visit_type, visit.status), ("EXAM", "SCHEDULED"))

    def test_existing_phone_or_nothing_chosen_is_refused(self):
        make_patient(7, phone="01099998888")
        response = self.book(new_patient_name="نفس المريض", new_patient_phone="01099998888")
        self.assertEqual(response.status_code, 200)
        self.assertIn("متسجّل للمريض مريض 7", response.content.decode())
        self.assertFalse(Patient.objects.filter(full_name="نفس المريض").exists())
        self.assertEqual(self.book().status_code, 200)   # no patient and no new name


class HistoryPhraseTests(TestCase):
    """History boxes: free text with a dropdown that learns the phrases typed most."""

    @classmethod
    def setUpTestData(cls):
        cls.doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR)
        cls.reception = User.objects.create_user("rec", password="x", role=User.Role.RECEPTION)

    def test_fragments(self):
        from .phrases import fragments
        self.assertEqual(fragments("سكر، ضغط\n- ربو. x"), {"سكر", "ضغط", "ربو"})

    def test_history_boxes_are_on_the_exam_sheet_only(self):
        self.client.force_login(self.reception)
        page = self.client.get(reverse("patients:create")).content.decode()
        self.assertEqual(page.count('class="phrase-pick"'), 0)
        for gone in ('name="national_id"', 'name="address"', 'name="email"', 'name="allergies"'):
            self.assertNotIn(gone, page)
        self.client.force_login(self.doctor)
        p = make_patient(1)
        sheet = self.client.get(reverse("patients:detail", args=[p.pk]), {"tab": "exam"}).content.decode()
        self.assertEqual(sheet.count('class="phrase-pick"'), 7)  # complaint + 4 history boxes + findings + requested tests
        self.assertIn('data-for="id_present_history"', sheet)
        import json
        self.assertIn(json.dumps("كتلة بالثدي"), sheet)  # the list each search box offers
        self.assertIn(json.dumps("بنسلين"), sheet)
        edit = self.client.get(reverse("patients:update", args=[p.pk])).content.decode()
        self.assertIn('name="national_id"', edit)                # still editable later

    def test_typed_phrase_joins_the_list_after_two_patients_and_rises(self):
        from .models import HistoryPhrase
        from .phrases import suggestions
        self.client.force_login(self.doctor)
        a, b = make_patient(1), make_patient(2)
        url = lambda p: reverse("patients:exam-save", args=[p.pk])
        self.client.post(url(a), {"present_history": "كتلة بالثدي، ألم بالكتف الأيمن"})
        self.client.post(url(a), {"present_history": "كتلة بالثدي، ألم بالكتف الأيمن"})  # same text again
        self.assertEqual(HistoryPhrase.objects.get(text="ألم بالكتف الأيمن").uses, 1)
        self.assertNotIn("ألم بالكتف الأيمن", suggestions("present_history"))
        self.client.post(url(b), {"present_history": "ألم بالكتف الأيمن منذ شهر"})        # different phrase
        self.client.post(url(b), {"present_history": "ألم بالكتف الأيمن منذ شهر\nألم بالكتف الأيمن"})
        self.assertIn("ألم بالكتف الأيمن", suggestions("present_history"))
        HistoryPhrase.objects.filter(text="ألم بالكتف الأيمن").update(uses=1000)
        self.assertEqual(suggestions("present_history")[0], "ألم بالكتف الأيمن")
        HistoryPhrase.objects.filter(text="ألم بالكتف الأيمن").update(is_hidden=True)
        self.assertNotIn("ألم بالكتف الأيمن", suggestions("present_history"))

    def test_exam_sheet_saves_and_learns_the_history_boxes(self):
        from .models import HistoryPhrase
        p = make_patient(1)
        self.client.force_login(self.doctor)
        self.client.post(reverse("patients:exam-save", args=[p.pk]),
                         {"chronic_diseases": "سكر، نقرس", "allergies": "بنسلين"})
        p.refresh_from_db()
        self.assertEqual((p.chronic_diseases, p.allergies), ("سكر، نقرس", "بنسلين"))
        self.assertEqual(HistoryPhrase.objects.get(field="chronic_diseases", text="نقرس").uses, 1)


class ExamSheetIsTheVisitRecordTests(TestCase):
    """One page for the doctor: the exam closes the day's visit and books the next one;
    the diagnosis and oncology treatment are written there, not on the reception's form."""

    @classmethod
    def setUpTestData(cls):
        cls.doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR)
        cls.reception = User.objects.create_user("rec", password="x", role=User.Role.RECEPTION)
        cls.patient = make_patient(1)

    def save(self, **data):
        self.client.force_login(self.doctor)
        return self.client.post(reverse("patients:exam-save", args=[self.patient.pk]), data, follow=True)

    def next_weekday(self, days):
        day = timezone.localdate() + timezone.timedelta(days=days)
        return day + timezone.timedelta(days=1) if day.weekday() == 4 else day

    def test_exam_closes_the_booked_visit(self):
        from followups.models import FollowUp
        visit = FollowUp.objects.create(patient=self.patient, doctor=self.doctor, scheduled_at=timezone.now(),
                                        status="CHECKED_IN", visit_type="EXAM")
        self.save(findings="كتلة 2 سم", visit_type="REVISIT", requested_tests="أشعة مقطعية")
        visit.refresh_from_db()
        exam = self.patient.exams.get()
        self.assertEqual((visit.status, visit.visit_type, exam.visit), ("COMPLETED", "REVISIT", visit))
        self.assertEqual(exam.requested_tests, "أشعة مقطعية")
        self.assertEqual(self.patient.followups.count(), 1)

    def test_walk_in_and_old_exam_record_a_completed_visit(self):
        self.save(findings="كشف بدون حجز")
        self.save(findings="كشف قديم", examined_on="2025-06-01")
        visits = list(self.patient.followups.order_by("scheduled_at"))
        self.assertEqual([v.status for v in visits], ["COMPLETED", "COMPLETED"])
        self.assertEqual(timezone.localtime(visits[0].scheduled_at).date(), timezone.datetime(2025, 6, 1).date())

    def test_next_visit_is_booked_for_real(self):
        day = self.next_weekday(14)
        page = self.save(findings="متابعة", next_visit_on=day.isoformat(), next_visit_at="11:30").content.decode()
        nxt = self.patient.followups.get(status="SCHEDULED")
        self.assertEqual((nxt.visit_type, nxt.doctor), ("REVISIT", self.doctor))
        local = timezone.localtime(nxt.scheduled_at)
        self.assertEqual((local.date(), local.strftime("%H:%M")), (day, "11:30"))
        self.assertIn("اتحجز موعد إعادة", page)
        self.save(next_visit_on=day.isoformat())          # same day again: no second booking
        self.assertEqual(self.patient.followups.filter(status="SCHEDULED").count(), 1)

    def test_next_visit_rejects_past_and_friday(self):
        friday = timezone.localdate() + timezone.timedelta(days=(4 - timezone.localdate().weekday()) % 7 or 7)
        for bad in (timezone.localdate().isoformat(), friday.isoformat()):
            self.save(findings="x", next_visit_on=bad)
        self.assertFalse(self.patient.followups.filter(status="SCHEDULED").exists())
        self.assertFalse(self.patient.exams.exists())    # invalid sheet: nothing saved

    def test_oncology_treatment_on_the_sheet_and_not_on_reception_form(self):
        self.save(treating_oncologist="د. هاني", chemotherapy_given="AC x4", tumor_location="الثدي الأيسر")
        self.patient.refresh_from_db()
        self.assertEqual((self.patient.treating_oncologist, self.patient.chemotherapy_given,
                          self.patient.tumor_location),
                         ("د. هاني", "AC x4", "الثدي الأيسر"))
        # «الحالة الحالية» is off the sheet (2026-12-13); a stored value stays
        Patient.objects.filter(pk=self.patient.pk).update(current_status="STABLE")
        page = self.client.get(reverse("patients:detail", args=[self.patient.pk]), {"tab": "exam"})
        self.assertNotContains(page, 'name="current_status"')
        self.save(findings="كشف", chemotherapy_given="AC x4")
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.current_status, "STABLE")
        self.client.force_login(self.reception)
        form = self.client.get(reverse("patients:create")).content.decode()
        for field in ('name="tumor_type"', 'name="chemotherapy_given"', 'name="treating_oncologist"'):
            self.assertNotIn(field, form)
        # editing as reception keeps what the doctor wrote
        self.client.post(reverse("patients:update", args=[self.patient.pk]),
                         {"full_name": self.patient.full_name, "phone": "01200000000"})
        self.patient.refresh_from_db()
        self.assertEqual((self.patient.phone, self.patient.chemotherapy_given), ("01200000000", "AC x4"))
        self.client.force_login(self.doctor)
        # the doctor's registration form has no diagnosis either: it is written once, on the exam sheet
        self.assertNotIn('name="tumor_type"', self.client.get(reverse("patients:create")).content.decode())

    def test_appointment_page_shows_the_exam_not_note_fields(self):
        from followups.models import FollowUp
        visit = FollowUp.objects.create(patient=self.patient, doctor=self.doctor, scheduled_at=timezone.now(),
                                        status="CHECKED_IN")
        self.save(findings="الجرح ملتئم")
        self.client.force_login(self.doctor)
        page = self.client.get(reverse("followups:update", args=[visit.pk])).content.decode()
        self.assertIn("الكشف في الزيارة دي", page)
        self.assertIn("الجرح ملتئم", page)
        self.assertNotIn('name="visit_notes"', page)
        self.assertNotIn('name="next_followup_date"', page)


class OneWayEachTests(TestCase):
    """Review items 7-10: one way to charge a visit, one attachments list for the doctor,
    one place for the visit status, the prescription's diagnosis from the file."""

    setUpTestData = classmethod(VisitFeeTests.setUpTestData.__func__)  # same users and prices (not its tests)

    def visit(self, **extra):
        from followups.models import FollowUp
        return FollowUp.objects.create(patient=make_patient(9), doctor=self.doctor, scheduled_at=timezone.now(),
                                       status="CHECKED_IN", visit_type="EXAM", **extra)

    def test_visit_fee_once_from_the_appointment_page(self):
        v = self.visit()
        self.client.force_login(self.reception)
        page = self.client.get(reverse("followups:update", args=[v.pk])).content.decode()
        self.assertIn(reverse("billing:visit-charge", args=[v.pk]), page)
        self.assertIn("تحصيل كشف", page)
        self.assertNotIn('name="status"', page.split("حالة الموعد:")[0])   # no status field in the form itself
        self.client.post(reverse("billing:visit-charge", args=[v.pk]), {"next": "/"})
        invoice = v.patient.invoices.get()
        page = self.client.get(reverse("followups:update", args=[v.pk])).content.decode()
        self.assertIn(invoice.invoice_number, page)
        # the invoice form for this visit sends to the existing invoice instead of a second one
        response = self.client.get(reverse("billing:create"), {"followup": v.pk})
        self.assertRedirects(response, reverse("billing:detail", args=[invoice.pk]))

    def test_free_invoice_starts_empty(self):
        self.client.force_login(self.admin)
        page = self.client.get(reverse("billing:create")).content.decode()
        self.assertNotIn("كشف أولي", page)

    def test_doctor_attachments_are_on_the_exam_sheet(self):
        p = make_patient(3)
        self.client.force_login(self.doctor)
        page = self.client.get(reverse("patients:detail", args=[p.pk]), {"tab": "attachments"}).content.decode()
        self.assertIn("ورقة الكشف", page)
        self.assertIn('name="findings"', page)                  # landed on the exam sheet
        self.client.force_login(self.reception)
        page = self.client.get(reverse("patients:detail", args=[p.pk]), {"tab": "attachments"}).content.decode()
        self.assertNotIn('name="findings"', page)

    def test_prescription_diagnosis_comes_from_the_file(self):
        from clinical.models import Prescription
        p = make_patient(4, tumor_type="فتق إربي - Inguinal hernia")
        self.client.force_login(self.doctor)
        form = self.client.get(reverse("clinical:prescription-create", args=[p.pk])).content.decode()
        self.assertIn("فتق إربي - Inguinal hernia", form)
        self.assertNotIn('name="diagnosis"', form)
        self.client.post(reverse("clinical:prescription-create", args=[p.pk]), {
            "items-TOTAL_FORMS": "1", "items-INITIAL_FORMS": "0", "diagnosis": "تشخيص تاني",
            "items-0-drug_name": "Cataflam 50 mg", "items-0-dose": "قرص", "items-0-duration": "5 أيام",
            "items-0-instructions": ""})
        self.assertEqual(Prescription.objects.get().diagnosis, "فتق إربي - Inguinal hernia")


class MatchingAndMergeTests(TestCase):
    """The same patient written differently is found; duplicate files are merged."""

    @classmethod
    def setUpTestData(cls):
        cls.doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR)
        cls.reception = User.objects.create_user("rec", password="x", role=User.Role.RECEPTION)

    def test_names_written_differently(self):
        from .matching import Matcher, name_words, phone_key, score
        self.assertEqual(name_words("أ/ أحمد عبد الله السيد"), ["احمد", "عبدالله", "السيد"])
        self.assertEqual(name_words("فاطمة مصطفى"), name_words("فاطمه مصطفي"))
        self.assertEqual(phone_key("+20 101 234 5678"), phone_key("01012345678"))
        self.assertEqual(score(name_words("محمد احمد علي"), name_words("محمد أحمد علي حسن")), 65)
        self.assertEqual(score(name_words("محمد علي"), name_words("محمود علي")), 0)
        p = make_patient(1, full_name="فاطمة عبد الرحمن محمود", phone="01011112222")
        found = Matcher().find("فاطمه عبدالرحمن محمود")
        self.assertEqual((found[0][0], found[0][1]), (p, 80))
        self.assertEqual(Matcher().find("x", phone="+201011112222")[0][1], 90)

    def test_merge_moves_everything_and_deletes_the_duplicate(self):
        from billing.models import Invoice
        from followups.models import FollowUp
        from .merge import merge_patients, possible_duplicates
        kept = make_patient(1, full_name="سامي فؤاد حسن", phone="01000000001", chronic_diseases="سكر")
        dup = make_patient(2, full_name="سامى فؤاد حسن محمود", phone="", national_id=None, birth_date=None,
                           chronic_diseases="ضغط", tumor_type="فتق إربي - Inguinal hernia")
        dup.national_id = None
        dup.save()
        FollowUp.objects.create(patient=dup, doctor=self.doctor, scheduled_at=timezone.now())
        Invoice.objects.create(patient=dup)
        self.assertIn((kept, dup), [(a, b) for a, b, s, why in possible_duplicates()])
        merge_patients(dup, kept)
        kept.refresh_from_db()
        self.assertFalse(Patient.objects.filter(pk=dup.pk).exists())
        self.assertEqual((kept.followups.count(), kept.invoices.count()), (1, 1))
        self.assertEqual(kept.tumor_type, "فتق إربي - Inguinal hernia")         # empty field filled
        self.assertIn("سكر", kept.chronic_diseases)
        self.assertIn("ضغط", kept.chronic_diseases)                              # both histories kept

    def test_merge_page(self):
        kept = make_patient(1, full_name="هالة سمير عبد الله")
        dup = make_patient(2, full_name="هاله سمير عبدالله")
        self.client.force_login(self.reception)
        self.assertEqual(self.client.get(reverse("patients:merge", args=[dup.pk])).status_code, 403)
        self.client.force_login(self.doctor)
        page = self.client.get(reverse("patients:merge", args=[dup.pk])).content.decode()
        self.assertIn(kept.file_number, page)                                     # offered as a candidate
        response = self.client.post(reverse("patients:merge", args=[dup.pk]), {"into": kept.pk, "action": "merge"})
        self.assertRedirects(response, reverse("patients:detail", args=[kept.pk]), fetch_redirect_response=False)
        self.assertFalse(Patient.objects.filter(pk=dup.pk).exists())
        self.assertIn("مفيش ملفات شكلها مكررة", self.client.get(reverse("patients:duplicates")).content.decode())


class NoRepeatAndOwnListsTests(TestCase):
    """Registration → exam sheet without writing anything twice; «حفظ وخروج»; the doctor's own lists."""

    @classmethod
    def setUpTestData(cls):
        cls.doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR)
        cls.reception = User.objects.create_user("rec", password="x", role=User.Role.RECEPTION)

    def test_doctor_registers_then_lands_on_the_exam_sheet(self):
        self.client.force_login(self.doctor)
        response = self.client.post(reverse("patients:create"), {"full_name": "مريض الدكتور", "first_visit": "EXAM"})
        p = Patient.objects.get(full_name="مريض الدكتور")
        self.assertRedirects(response, reverse("patients:detail", args=[p.pk]) + "?tab=exam",
                             fetch_redirect_response=False)
        self.client.force_login(self.reception)
        response = self.client.post(reverse("patients:create"), {"full_name": "مريض الاستقبال", "first_visit": ""})
        p = Patient.objects.get(full_name="مريض الاستقبال")
        self.assertRedirects(response, reverse("patients:detail", args=[p.pk]), fetch_redirect_response=False)

    def test_save_and_leave_or_stay(self):
        p = make_patient(1)
        self.client.force_login(self.doctor)
        url = reverse("patients:exam-save", args=[p.pk])
        self.assertRedirects(self.client.post(url, {"findings": "x", "then": "out"}), reverse("dashboard-home"),
                             fetch_redirect_response=False)
        response = self.client.post(url, {"findings": "y", "then": "stay"})
        self.assertEqual(response["Location"], reverse("patients:detail", args=[p.pk]) + "?tab=exam#labs")

    def test_new_phrase_from_the_dropdown(self):
        from .models import HistoryPhrase
        from .phrases import suggestions
        self.client.force_login(self.reception)          # reception writes history at registration too
        response = self.client.post(reverse("patients:phrase-add"), {"field": "allergies", "text": "  حساسية  من الفول "})
        self.assertEqual(response.json(), {"text": "حساسية من الفول", "category": ""})
        self.assertIn("حساسية من الفول", suggestions("allergies"))
        self.assertEqual(self.client.post(reverse("patients:phrase-add"), {"field": "x", "text": "y"}).status_code, 400)
        self.client.force_login(self.doctor)
        page = self.client.get(reverse("patients:detail", args=[make_patient(2).pk]), {"tab": "exam"}).content.decode()
        self.assertIn('data-add-url="' + reverse("patients:phrase-add") + '"', page)

    def test_lists_page(self):
        from .models import Diagnosis, HistoryPhrase
        from .forms import diagnosis_groups
        self.client.force_login(self.reception)
        self.assertEqual(self.client.get(reverse("patients:lists")).status_code, 403)
        self.client.force_login(self.doctor)
        url = reverse("patients:lists")
        self.client.post(url, {"action": "add_dx", "text": "ورم بالغدة اللعابية", "category": "ENDOCRINE"})
        dx = Diagnosis.objects.get(name="ورم بالغدة اللعابية")
        self.assertEqual((dx.category, dx.is_active), ("ENDOCRINE", True))
        self.client.post(url, {"action": "toggle_dx", "pk": dx.pk})
        self.assertNotIn("ورم بالغدة اللعابية", [n for _, names, *_ in diagnosis_groups() for n in names])
        self.client.post(url, {"action": "add_phrase", "text": "ألم بالكتف", "field": "present_history"})
        phrase = HistoryPhrase.objects.get(text="ألم بالكتف")
        self.client.post(url, {"action": "toggle_phrase", "pk": phrase.pk})
        phrase.refresh_from_db()
        self.assertTrue(phrase.is_hidden)
        self.assertIn("قوائمي", self.client.get(url).content.decode())


class ComplaintAreaTests(TestCase):
    """Reception records the general diagnosis (organ / area); the doctor sees it and its group first."""

    def test_area_shown_to_the_doctor_and_its_group_first(self):
        from followups.models import FollowUp
        doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR)
        p = make_patient(1, complaint_area="ANAL")
        FollowUp.objects.create(patient=p, doctor=doctor, scheduled_at=timezone.now(), status="CHECKED_IN")
        self.client.force_login(doctor)
        home = self.client.get(reverse("dashboard-home")).content.decode()
        self.assertIn("الشرج (بواسير / شرخ / ناسور)", home)
        sheet = self.client.get(reverse("patients:detail", args=[p.pk]), {"tab": "exam"}).content.decode()
        self.assertIn('data-prefer="الشرج والمستقيم"', sheet)


class PatientListShowTests(TestCase):
    """The patient list opens on today's patients; «كل المرضى» / a chosen date; search looks everywhere."""

    def test_today_by_default_then_all_date_and_search(self):
        from datetime import timedelta
        from followups.models import FollowUp
        doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR)
        today_new = make_patient(1, full_name="مريض اتسجل النهارده")
        old = make_patient(2, full_name="مريض قديم جاي النهارده", registered_on=date(2025, 1, 5))
        FollowUp.objects.create(patient=old, doctor=doctor, scheduled_at=timezone.now())
        other = make_patient(3, full_name="مريض يوم تاني", registered_on=date(2025, 3, 9))
        FollowUp.objects.create(patient=other, doctor=doctor,
                                scheduled_at=timezone.make_aware(timezone.datetime(2025, 3, 9, 10, 0)))
        self.client.force_login(doctor)
        url = reverse("patients:list")
        names = lambda r: [p.full_name for p in r.context["page"]]
        self.assertEqual(set(names(self.client.get(url))), {"مريض اتسجل النهارده", "مريض قديم جاي النهارده"})
        self.assertEqual(len(names(self.client.get(url, {"show": "all"}))), 3)
        self.assertEqual(names(self.client.get(url, {"show": "date", "date": "2025-03-09"})), ["مريض يوم تاني"])
        self.assertEqual(names(self.client.get(url, {"q": "يوم تاني"})), ["مريض يوم تاني"])   # search: all
        # a chosen month: a visit in it, or the file opened in it
        self.assertEqual(names(self.client.get(url, {"show": "month", "month": "2025-03"})), ["مريض يوم تاني"])
        self.assertEqual(names(self.client.get(url, {"show": "month", "month": "2025-01"})), ["مريض قديم جاي النهارده"])
        this_month = timezone.localdate().strftime("%Y-%m")
        self.assertEqual(set(names(self.client.get(url, {"show": "month", "month": this_month}))),
                         {"مريض اتسجل النهارده", "مريض قديم جاي النهارده"})
        bad = self.client.get(url, {"show": "month", "month": "junk"})     # falls back to this month
        self.assertEqual(bad.context["month"], timezone.localdate().replace(day=1))
        self.assertNotContains(self.client.get(url), 'name="status"')       # no status filter any more


class CodeReviewFixesTests(TestCase):
    """Fixes from the code review of 2026-10-07."""

    @classmethod
    def setUpTestData(cls):
        cls.doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR)
        cls.reception = User.objects.create_user("rec", password="x", role=User.Role.RECEPTION)

    def test_invalid_exam_sheet_keeps_what_was_typed(self):
        p = make_patient(1)
        friday = timezone.localdate() + timezone.timedelta(days=(4 - timezone.localdate().weekday()) % 7 or 7)
        self.client.force_login(self.doctor)
        response = self.client.post(reverse("patients:exam-save", args=[p.pk]), {
            "findings": "فحص طويل كتبه الطبيب", "decision_notes": "تفاصيل مهمة", "next_visit_on": friday.isoformat()})
        self.assertEqual(response.status_code, 400)
        page = response.content.decode()
        self.assertIn("فحص طويل كتبه الطبيب", page)
        self.assertIn("تفاصيل مهمة", page)
        self.assertIn("يوم الجمعة إجازة العيادة", page)
        self.assertFalse(p.exams.exists())

    def test_new_caller_checked_like_the_import(self):
        make_patient(5, full_name="سعاد أحمد يوسف", phone="01012345678")
        self.client.force_login(self.reception)
        when = (timezone.localtime() + timezone.timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
        base = {"doctor": self.doctor.pk, "scheduled_at": when}
        url = reverse("followups:create")
        page = self.client.post(url, {**base, "new_patient_name": "x", "new_patient_phone": "+20 101 234 5678"})
        self.assertIn("متسجّل للمريض سعاد أحمد يوسف", page.content.decode())
        page = self.client.post(url, {**base, "new_patient_name": "سعاد احمد يوسف محمد"})
        self.assertIn("فيه مريض اسمه قريب", page.content.decode())
        self.assertFalse(Patient.objects.filter(full_name="سعاد احمد يوسف محمد").exists())
        self.client.post(url, {**base, "new_patient_name": "سعاد احمد يوسف محمد", "new_patient_confirm": "on"})
        self.assertTrue(Patient.objects.filter(full_name="سعاد احمد يوسف محمد").exists())

    def test_past_day_is_history(self):
        from followups.models import FollowUp
        p = make_patient(6)
        past = timezone.now() - timezone.timedelta(days=2)
        FollowUp.objects.create(patient=p, doctor=self.doctor, scheduled_at=past, status="SCHEDULED")
        self.client.force_login(self.reception)
        page = self.client.get("/", {"date": timezone.localtime(past).date().isoformat()}).content.decode()
        self.assertIn("ما اتسجّلش حضوره", page)
        self.assertNotIn("متأخر", page)

    def test_registration_page_gets_the_arrival_rule_from_the_server(self):
        self.client.force_login(self.reception)
        page = self.client.get(reverse("patients:create")).content.decode()
        self.assertIn('data-arrived-within="15"', page)
        self.assertIn("data-server-now=", page)


class OldPatientNewVisitTests(TestCase):
    """An old patient comes again: a new visit in the same file (same number and first-visit date),
    and registering them again shows their file instead of opening a second one."""

    @classmethod
    def setUpTestData(cls):
        from decimal import Decimal
        from billing.models import ConsultationPrice
        cls.reception = User.objects.create_user("rec", password="x", role=User.Role.RECEPTION)
        cls.doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR)
        ConsultationPrice.objects.create(consultation_type="INITIAL", price=Decimal("200"))
        ConsultationPrice.objects.create(consultation_type="FOLLOWUP", price=Decimal("30"))
        cls.old = Patient.objects.create(full_name="محمد أحمد علي", phone="01011112222",
                                         registered_on=date(2025, 3, 1))

    def test_new_visit_keeps_the_file_and_charges_the_fee(self):
        from followups.models import FollowUp
        number = self.old.file_number
        self.client.force_login(self.reception)
        page = self.client.get(reverse("patients:visit", args=[self.old.pk])).content.decode()
        self.assertIn(number, page)
        self.client.post(reverse("patients:visit", args=[self.old.pk]), {
            "first_visit": "REVISIT", "visit_fee": "30", "fee_method": "CASH", "fee_collected": "on"})
        self.old.refresh_from_db()
        self.assertEqual((self.old.file_number, self.old.registered_on), (number, date(2025, 3, 1)))
        visit = FollowUp.objects.get(patient=self.old)
        self.assertEqual((visit.visit_type, visit.status), ("REVISIT", FollowUp.VisitStatus.CHECKED_IN))
        self.assertEqual(self.old.invoices.get().total_amount, 30)
        self.assertEqual(Patient.objects.count(), 1)

    def _book_today(self, minutes_from_now=-30, status="SCHEDULED"):
        from followups.models import FollowUp
        return FollowUp.objects.create(
            patient=self.old, doctor=self.doctor, visit_type="REVISIT", status=status,
            scheduled_at=timezone.now() + timedelta(minutes=minutes_from_now))

    def test_booked_patient_arrives_on_the_same_visit(self):
        """A patient booked for today who comes: the visit page checks them in on that booking
        (type, fee, uploads) instead of adding a second visit that day."""
        from followups.models import FollowUp
        booked = self._book_today()
        self.client.force_login(self.reception)
        page = self.client.get(reverse("patients:visit", args=[self.old.pk])).content.decode()
        self.assertIn("سجّل حضوره على الموعد", page)
        self.client.post(reverse("patients:visit", args=[self.old.pk]), {
            "first_visit": "EXAM", "visit_fee": "200", "fee_method": "CASH", "fee_collected": "on"})
        self.assertEqual(FollowUp.objects.filter(patient=self.old).count(), 1)
        booked.refresh_from_db()
        self.assertEqual((booked.status, booked.visit_type), (FollowUp.VisitStatus.CHECKED_IN, "EXAM"))
        self.assertIsNotNone(booked.checked_in_at)
        self.assertEqual(booked.invoice_set.get().total_amount, 200)

    def test_patient_already_here_is_not_registered_or_charged_twice(self):
        from followups.models import FollowUp
        here = self._book_today(status="CHECKED_IN")
        self.client.force_login(self.reception)
        data = {"first_visit": "REVISIT", "visit_fee": "30", "fee_method": "CASH", "fee_collected": "on"}
        self.client.post(reverse("patients:visit", args=[self.old.pk]), data)
        self.client.post(reverse("patients:visit", args=[self.old.pk]), data)
        self.assertEqual(FollowUp.objects.filter(patient=self.old).count(), 1)
        self.assertEqual(here.invoice_set.count(), 1)
        here.refresh_from_db()
        self.assertEqual(here.status, FollowUp.VisitStatus.CHECKED_IN)

    def test_second_booking_on_a_booked_day_is_refused(self):
        from followups.models import FollowUp
        day = timezone.localtime(timezone.now() + timedelta(days=3)).replace(hour=11, minute=0)
        FollowUp.objects.create(patient=self.old, doctor=self.doctor, visit_type="REVISIT",
                                status="SCHEDULED", scheduled_at=day)
        self.client.force_login(self.reception)
        response = self.client.post(reverse("patients:visit", args=[self.old.pk]), {
            "first_visit": "REVISIT", "visit_at": day.replace(hour=13).strftime("%Y-%m-%dT%H:%M")})
        self.assertEqual(response.status_code, 200)
        self.assertIn("عنده موعد يوم", response.content.decode())
        self.assertEqual(FollowUp.objects.filter(patient=self.old).count(), 1)

    def test_cancelled_booking_does_not_block_a_new_visit(self):
        from followups.models import FollowUp
        self._book_today(status="CANCELLED")
        self.client.force_login(self.reception)
        self.client.post(reverse("patients:visit", args=[self.old.pk]), {"first_visit": "REVISIT"})
        self.assertEqual(FollowUp.objects.filter(patient=self.old, status="CHECKED_IN").count(), 1)

    def test_doctor_goes_on_to_the_exam_sheet(self):
        self.client.force_login(self.doctor)
        response = self.client.post(reverse("patients:visit", args=[self.old.pk]), {"first_visit": "EXAM"})
        self.assertRedirects(response, reverse("patients:detail", args=[self.old.pk]) + "?tab=exam",
                             fetch_redirect_response=False)

    def test_registering_an_old_patient_again_shows_their_file(self):
        self.client.force_login(self.reception)
        data = {"full_name": "محمد احمد على", "first_visit": "EXAM"}
        page = self.client.post(reverse("patients:create"), data).content.decode()
        self.assertEqual(Patient.objects.count(), 1)
        self.assertIn(reverse("patients:visit", args=[self.old.pk]), page)
        self.client.post(reverse("patients:create"), {**data, "new_patient_confirm": "on"})
        self.assertEqual(Patient.objects.count(), 2)  # really another patient

    def test_file_opening_and_postop_visits_are_free(self):
        from billing.visits import visit_prices
        prices = visit_prices()
        self.assertEqual((prices["FILE"], prices["POSTOP"], prices["EXAM"], prices["REVISIT"]), (0, 0, 200, 30))
        self.client.force_login(self.reception)
        for kind in ("FILE", "POSTOP"):
            self.client.post(reverse("patients:visit", args=[self.old.pk]), {
                "first_visit": kind, "visit_fee": "0", "fee_method": "CASH", "fee_collected": "on"})
        self.assertFalse(self.old.invoices.exists())

    def test_exam_sheet_keeps_todays_visit_type(self):
        self.client.force_login(self.reception)
        self.client.post(reverse("patients:visit", args=[self.old.pk]), {"first_visit": "POSTOP"})
        from .forms import ExamSheetForm
        self.assertEqual(ExamSheetForm(patient=self.old).initial["visit_type"], "POSTOP")

    def test_revisit_is_added_and_the_first_exam_stays(self):
        """Full path: first exam on an old date → the patient comes again (إعادة) → the doctor's
        sheet adds a second entry; the first exam, the file number and the file date are unchanged."""
        number = self.old.file_number
        self.client.force_login(self.doctor)
        sheet = {"examined_on": "2025-03-01", "visit_type": "EXAM", "findings": "الكشف الأول: كتلة بالثدي",
                 "current_status": "UNDER_EVALUATION"}
        self.client.post(reverse("patients:exam-save", args=[self.old.pk]), sheet)
        first = self.old.exams.get()
        self.client.force_login(self.reception)
        self.client.post(reverse("patients:visit", args=[self.old.pk]), {"first_visit": "REVISIT"})
        self.client.force_login(self.doctor)
        page = self.client.get(reverse("patients:detail", args=[self.old.pk]) + "?tab=exam").content.decode()
        self.assertIn('value="REVISIT" selected', page)
        self.assertIn("الكشف الأول", page)
        self.client.post(reverse("patients:exam-save", args=[self.old.pk]), {
            **sheet, "examined_on": timezone.localdate().isoformat(), "visit_type": "REVISIT",
            "findings": "إعادة: نتيجة الأشعة"})
        self.old.refresh_from_db()
        self.assertEqual((self.old.file_number, self.old.registered_on), (number, date(2025, 3, 1)))
        latest, kept = self.old.exams.all()
        self.assertEqual((kept.pk, kept.findings, kept.examined_at.date()),
                         (first.pk, "الكشف الأول: كتلة بالثدي", date(2025, 3, 1)))
        self.assertEqual((latest.visit_type, latest.findings), ("REVISIT", "إعادة: نتيجة الأشعة"))

    def test_opening_the_file_again_edits_without_a_new_visit(self):
        """No visit today: the sheet corrects the latest exam in place (same entry, same date, no
        new visit); «كشف جديد» is still there when the patient is actually here."""
        from followups.models import FollowUp
        self.client.force_login(self.doctor)
        sheet = {"examined_on": "2025-03-01", "visit_type": "EXAM", "findings": "كتلة 3 سم",
                 "current_status": "UNDER_EVALUATION"}
        self.client.post(reverse("patients:exam-save", args=[self.old.pk]), sheet)
        first = self.old.exams.get()
        visits = FollowUp.objects.filter(patient=self.old).count()
        page = self.client.get(reverse("patients:detail", args=[self.old.pk]) + "?tab=exam").content.decode()
        self.assertIn(f'name="edit" value="{first.pk}"', page)
        self.assertIn("بتعدّل كشف", page)
        for text in ("كتلة 3 سم · تعديل بعد مراجعة الأشعة", "تعديل تاني"):  # opened and saved twice
            response = self.client.post(reverse("patients:exam-save", args=[self.old.pk]),
                                        {**sheet, "findings": text, "edit": first.pk})
            self.assertRedirects(response, reverse("dashboard-home"), fetch_redirect_response=False)
        exam = self.old.exams.get()
        self.assertEqual((exam.pk, exam.findings, exam.visit_type, exam.examined_at.date()),
                         (first.pk, "تعديل تاني", "EXAM", date(2025, 3, 1)))
        self.assertEqual(FollowUp.objects.filter(patient=self.old).count(), visits)
        self.old.refresh_from_db()
        self.assertEqual(self.old.registered_on, date(2025, 3, 1))
        new = self.client.get(reverse("patients:detail", args=[self.old.pk]) + "?tab=exam&new=1").content.decode()
        self.assertIn('name="edit" value=""', new)

    def test_edit_only_keeps_the_date_and_has_its_own_buttons(self):
        """«تعديل فقط»: the date can't be moved while editing (a posted date is ignored); the
        header's «✎ تعديل آخر كشف» and a done visit's «✎ تعديل الكشف» open that exam."""
        from followups.models import FollowUp
        self.client.force_login(self.doctor)
        sheet = {"examined_on": "2025-03-01", "visit_type": "EXAM", "findings": "كتلة",
                 "current_status": "UNDER_EVALUATION"}
        self.client.post(reverse("patients:exam-save", args=[self.old.pk]), sheet)
        exam = self.old.exams.get()
        detail = reverse("patients:detail", args=[self.old.pk])
        self.assertContains(self.client.get(detail), f"?tab=exam&amp;edit={exam.pk}")
        self.assertContains(self.client.get(detail + f"?tab=exam&edit={exam.pk}"), "تعديل فقط: تاريخ الكشف ثابت")
        self.client.post(reverse("patients:exam-save", args=[self.old.pk]),
                         {**sheet, "examined_on": "2025-04-10", "findings": "كتلة + إضافة", "edit": exam.pk})
        exam.refresh_from_db()
        self.assertEqual((exam.findings, exam.examined_at.date()), ("كتلة + إضافة", date(2025, 3, 1)))
        self.assertEqual(self.old.exams.count(), 1)
        # a done visit on the day list opens its own exam, even when it isn't the latest
        page = self.client.get(detail + f"?tab=exam&visit={exam.visit_id}").content.decode()
        self.assertIn(f'name="edit" value="{exam.pk}"', page)
        self.assertEqual(FollowUp.objects.get(pk=exam.visit_id).status, "COMPLETED")
        day = self.client.get(reverse("dashboard-home"), {"date": "2025-03-01"}).content.decode()
        self.assertIn(f"?tab=exam&amp;visit={exam.visit_id}", day)

    def test_saving_twice_on_the_visit_day_keeps_one_exam(self):
        self.client.force_login(self.reception)
        self.client.post(reverse("patients:visit", args=[self.old.pk]), {"first_visit": "REVISIT"})
        self.client.force_login(self.doctor)
        url = reverse("patients:exam-save", args=[self.old.pk])
        sheet = {"examined_on": timezone.localdate().isoformat(), "visit_type": "REVISIT",
                 "findings": "إعادة", "current_status": "UNDER_EVALUATION"}
        self.client.post(url, {**sheet, "edit": ""})
        exam = self.old.exams.get()
        page = self.client.get(reverse("patients:detail", args=[self.old.pk]) + "?tab=exam").content.decode()
        self.assertIn(f'name="edit" value="{exam.pk}"', page)  # opened again: that same exam
        self.client.post(url, {**sheet, "findings": "إعادة · بعد التحاليل", "edit": exam.pk})
        self.assertEqual(list(self.old.exams.values_list("findings", flat=True)), ["إعادة · بعد التحاليل"])


class HistoryFollowsDiagnosisTests(TestCase):
    """The complaint list is grouped by diagnosis: the sheet starts from the patient's group, new
    phrases join the group of the diagnosis, templates carry their group."""

    @classmethod
    def setUpTestData(cls):
        cls.doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR)

    def test_phrases_have_groups_and_the_sheet_starts_from_the_diagnosis(self):
        import json
        from .models import HistoryPhrase
        self.assertEqual(HistoryPhrase.objects.get(field="present_history", text="كتلة بالثدي").category, "BREAST")
        self.assertEqual(HistoryPhrase.objects.get(field="present_history", text="نزيف شرجي").category, "ANORECTAL")
        p = Patient.objects.create(full_name="مريضة ثدي", complaint_area="BREAST")
        self.client.force_login(self.doctor)
        page = self.client.get(reverse("patients:detail", args=[p.pk]), {"tab": "exam"}).content.decode()
        self.assertIn('data-category="BREAST"', page)
        self.assertIn(json.dumps(["كتلة بالثدي", "BREAST"]), page)
        self.assertIn('id="phrase-related"', page)

    def test_learned_and_added_phrases_take_the_diagnosis_group(self):
        from .models import Diagnosis, HistoryPhrase
        Diagnosis.objects.get_or_create(name="ناسور شرجي", defaults={"category": "ANORECTAL"})
        p = Patient.objects.create(full_name="مريض شرج")
        self.client.force_login(self.doctor)
        self.client.post(reverse("patients:exam-save", args=[p.pk]), {
            "present_history": "ألم وإفرازات من فتحة جنب الشرج", "tumor_type": "ناسور شرجي",
            "examined_on": timezone.localdate().isoformat(), "visit_type": "EXAM", "current_status": "UNDER_EVALUATION"})
        self.assertEqual(HistoryPhrase.objects.get(text="ألم وإفرازات من فتحة جنب الشرج").category, "ANORECTAL")
        r = self.client.post(reverse("patients:phrase-add"),
                             {"field": "present_history", "text": "حكة حول الشرج", "category": "ANORECTAL"})
        self.assertEqual(r.json(), {"text": "حكة حول الشرج", "category": "ANORECTAL"})
        r = self.client.post(reverse("patients:phrase-add"),
                             {"field": "allergies", "text": "حساسية جديدة", "category": "ANORECTAL"})
        self.assertEqual(r.json()["category"], "")  # only complaints are grouped

    def test_a_short_typed_diagnosis_still_finds_its_group(self):
        from .forms import ExamSheetForm
        from .models import Diagnosis
        Diagnosis.objects.create(name="سرطان الثدي", category="OTHER")  # typed once, landed in «أخرى»
        self.assertEqual(ExamSheetForm.diagnosis_category("سرطان الثدي"), "BREAST")
        self.assertEqual(ExamSheetForm.diagnosis_category("حاجة مش في القائمة"), "")


class RevisitSheetTests(TestCase):
    """A revisit opens a short sheet: a summary card and the stable blocks folded."""

    @classmethod
    def setUpTestData(cls):
        cls.doc = User.objects.create_user("revdoc", password="x", role=User.Role.DOCTOR)
        cls.p = Patient.objects.create(full_name="مريضة متابعة", tumor_type="سرطان الثدي",
                                       present_history="كتلة بالثدي", tnm_t="2")
        ClinicalExam.objects.create(patient=cls.p, doctor=cls.doc, findings="فحص سابق",
                                    requested_tests="CBC، CEA",
                                    examined_at=timezone.now() - timedelta(days=1))
        cls.url = reverse("patients:detail", args=[cls.p.pk]) + "?tab=exam"

    def setUp(self):
        self.client.force_login(self.doc)

    def test_first_exam_keeps_the_full_sheet(self):
        ClinicalExam.objects.all().delete()
        r = self.client.get(self.url)
        self.assertFalse(r.context["revisit"])
        self.assertNotContains(r, 'id="revisit-summary"')

    def test_revisit_opens_short_with_a_summary(self):
        r = self.client.get(self.url + "&new=1")
        self.assertTrue(r.context["revisit"])
        self.assertContains(r, 'id="revisit-summary"')
        self.assertContains(r, "سرطان الثدي")
        self.assertContains(r, "كتلة بالثدي")
        self.assertContains(r, '<details class="edit-block"', count=2)  # closed: no "open"
        self.assertNotContains(r, 'class="edit-block" open')
        self.assertContains(r, 'name="present_history"')  # still posted

    def test_full_link_shows_todays_sheet(self):
        r = self.client.get(self.url + "&full=1")
        self.assertFalse(r.context["revisit"])

    def test_editing_an_old_exam_is_a_revisit_and_stays_an_edit(self):
        newer = ClinicalExam.objects.create(patient=self.p, doctor=self.doc, findings="x")
        r = self.client.get(self.url + f"&edit={newer.pk}")
        self.assertTrue(r.context["revisit"])
        self.assertContains(r, f'name="edit" value="{newer.pk}"')

    def test_error_opens_the_folded_blocks(self):
        friday = next(timezone.localdate() + timedelta(days=i) for i in range(1, 8)
                      if (timezone.localdate() + timedelta(days=i)).weekday() == 4)
        r = self.client.post(reverse("patients:exam-save", args=[self.p.pk]),
                             {"findings": "تحسّن", "next_visit_on": friday.isoformat(),
                              "present_history": "كتلة بالثدي"})
        self.assertEqual(r.status_code, 400)
        self.assertContains(r, '<details class="edit-block" open', count=2, status_code=400)

    def test_next_step_slot_on_both_sheets(self):
        slot = 'id="next-step"'
        revisit = self.client.get(self.url + "&new=1")
        self.assertTrue(revisit.context["revisit"])
        self.assertContains(revisit, slot, count=1)
        ClinicalExam.objects.all().delete()
        full = self.client.get(self.url)
        self.assertFalse(full.context["revisit"])
        self.assertContains(full, slot, count=1)

    def test_general_surgery_summary_has_no_oncology_lines(self):
        Patient.objects.filter(pk=self.p.pk).update(is_general_surgery=True)
        r = self.client.get(self.url + "&new=1")
        html = r.content.decode()
        summary = html[html.index('id="revisit-summary"'):]
        summary = summary[:summary.index("</section>")]
        self.assertNotIn("TNM", summary)  # the rest of the sheet keeps its hidden oncology block
        self.assertIn("كتلة بالثدي", summary)

    def test_full_link_of_a_new_exam_keeps_new(self):
        r = self.client.get(self.url + "&new=1")
        self.assertTrue(r.context["revisit"])
        self.assertContains(r, "?tab=exam&amp;full=1&amp;new=1")

    def test_append_dated(self):
        from .forms import append_dated
        self.assertEqual(append_dated("كتلة بالثدي", " ألم بالعظام ", date(2026, 11, 14)),
                         "كتلة بالثدي\n2026-11-14: ألم بالعظام")
        self.assertEqual(append_dated("", "ألم", date(2026, 11, 14)), "2026-11-14: ألم")
        self.assertEqual(append_dated("كتلة", "  ", date(2026, 11, 14)), "كتلة")

    def test_new_symptoms_join_the_history_and_trend_only_saves_one_exam(self):
        save = reverse("patients:exam-save", args=[self.p.pk])
        self.client.post(save, {"findings": "تحسّن", "present_history": "كتلة بالثدي", "new_symptoms": "ألم بالعظام"})
        self.p.refresh_from_db()
        self.assertEqual(self.p.present_history, f"كتلة بالثدي\n{timezone.localdate():%Y-%m-%d}: ألم بالعظام")
        self.assertEqual(self.p.exams.filter(findings="تحسّن").count(), 1)

    def test_no_new_symptoms_leaves_the_history(self):
        self.client.post(reverse("patients:exam-save", args=[self.p.pk]),
                         {"findings": "زي ما هو", "present_history": "كتلة بالثدي"})
        self.p.refresh_from_db()
        self.assertEqual(self.p.present_history, "كتلة بالثدي")

    def test_new_symptoms_field_only_in_revisit_mode(self):
        self.assertContains(self.client.get(self.url + "&new=1"), 'name="new_symptoms"')
        self.assertNotContains(self.client.get(self.url + "&full=1"), 'name="new_symptoms"')

    def test_result_lines(self):
        from .forms import result_lines
        self.assertEqual(result_lines("CBC، CEA\nCT chest; Vit. D"), "CBC: \nCEA: \nCT chest: \nVit. D: ")
        self.assertEqual(result_lines(" ،\n"), "")

    def test_revisit_has_trend_and_result_buttons_above_the_diagnosis(self):
        html = self.client.get(self.url + "&new=1").content.decode()
        for word in ("تحسّن", "زي ما هو", "أسوأ"):
            self.assertIn(f'data-text="{word}"', html)
        self.assertIn('data-text="CBC: \nCEA: "', html)
        self.assertLess(html.index('name="findings"'), html.index('name="tumor_type"'))

    def test_no_result_button_without_requested_tests(self):
        ClinicalExam.objects.update(requested_tests="")
        self.assertNotContains(self.client.get(self.url + "&new=1"), "نتايج الفحوصات")

    def test_only_the_latest_previous_exam_is_open(self):
        for i in range(3):
            ClinicalExam.objects.create(patient=self.p, doctor=self.doc, findings=f"old {i}",
                                        examined_at=timezone.now() - timedelta(days=10 + i))
        html = self.client.get(self.url).content.decode()
        self.assertIn('<details class="older-exams">', html)          # closed
        before, older = html.split('<details class="older-exams">', 1)
        newest = self.p.exams.order_by("-examined_at").first()
        self.assertIn(f"edit={newest.pk}", before)                    # newest stays open
        for e in self.p.exams.exclude(pk=newest.pk):
            self.assertIn(f"edit={e.pk}", older)

    def test_requested_tests_list_is_seeded_and_shown(self):
        from .models import HistoryPhrase
        seeded = set(HistoryPhrase.objects.filter(field="requested_tests").values_list("text", flat=True))
        self.assertTrue({"CBC", "CEA", "CA 15-3", "CA 19-9", "وظايف كبد", "وظايف كلى", "US", "CT", "MRI",
                         "Mammogram", "PET-CT"} <= seeded)
        self.assertContains(self.client.get(self.url + "&new=1"), 'data-field="requested_tests"')

    def test_requested_tests_are_learned(self):
        from .models import HistoryPhrase
        save = reverse("patients:exam-save", args=[self.p.pk])
        self.client.post(save, {"findings": "تحسّن", "present_history": "كتلة بالثدي", "requested_tests": "CBC، Bone scan"})
        self.assertEqual(HistoryPhrase.objects.get(field="requested_tests", text="CBC").uses, 1)

    def test_template_picker_opens_a_folded_box_it_writes_into(self):
        html = self.client.get(self.url + "&new=1").content.decode()
        self.assertIn('box.closest("details")', html)

    def test_result_button_never_offers_the_exams_own_tests(self):
        save = reverse("patients:exam-save", args=[self.p.pk])
        r = self.client.post(save, {"findings": "تحسّن", "present_history": "كتلة بالثدي",
                                    "requested_tests": "MRI، Bone scan", "then": "stay"}, follow=True)
        self.assertEqual(r.status_code, 200)
        self.assertIsNotNone(r.context["editing"])
        # the exam just saved is being edited: the previous exam's tests (CBC، CEA) drive the button
        self.assertContains(r, 'data-text="CBC: \nCEA: "')
        self.assertNotContains(r, "MRI: ")
        self.assertNotContains(r, "Bone scan: ")

    def test_no_result_button_when_only_the_edited_exam_has_tests(self):
        ClinicalExam.objects.all().delete()
        e = ClinicalExam.objects.create(patient=self.p, doctor=self.doc, findings="a", requested_tests="MRI")
        ClinicalExam.objects.create(patient=self.p, doctor=self.doc, findings="b",
                                    examined_at=timezone.now() + timedelta(minutes=1))
        r = self.client.get(self.url + f"&edit={e.pk}")  # older exam: nothing older asked for tests
        self.assertIsNone(r.context["last_requested"])
        self.assertNotContains(r, "نتايج الفحوصات")

    def test_first_visit_saved_and_continued_reopens_the_full_sheet(self):
        ClinicalExam.objects.all().delete()
        save = reverse("patients:exam-save", args=[self.p.pk])
        r = self.client.post(save, {"findings": "أول كشف", "present_history": "كتلة", "then": "stay"}, follow=True)
        self.assertEqual(self.p.exams.count(), 1)
        self.assertFalse(r.context["revisit"])
        self.assertNotContains(r, 'id="revisit-summary"')


class NewExamTemplateTests(TestCase):
    """«＋ أخرى: قالب جديد…» on the exam sheet saves a template the doctor can pick at once."""

    def test_doctor_adds_a_template_reception_cannot(self):
        from clinical.models import ExamTemplate
        doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR)
        reception = User.objects.create_user("rec", password="x", role=User.Role.RECEPTION)
        p = make_patient(1)
        url = reverse("patients:template-add")
        self.client.force_login(doctor)
        sheet = self.client.get(reverse("patients:detail", args=[p.pk]), {"tab": "exam"})
        self.assertContains(sheet, "＋ أخرى: قالب جديد…")
        data = {"name": "  كشف  دوالي الخصية ", "category": "HERNIA", "history": "تورم بالخصية …",
                "findings": "دوالي درجة …"}
        made = self.client.post(url, data).json()
        tpl = ExamTemplate.objects.get(pk=made["id"])
        self.assertEqual((tpl.name, tpl.category, tpl.findings_text, tpl.is_active),
                         ("كشف دوالي الخصية", "HERNIA", "دوالي درجة …", True))
        self.assertTrue(made["gs"])
        self.assertContains(self.client.get(reverse("patients:detail", args=[p.pk]), {"tab": "exam"}),
                            "كشف دوالي الخصية")
        self.assertEqual(self.client.post(url, data).status_code, 400)               # same name
        self.assertEqual(self.client.post(url, {"name": "فاضي"}).status_code, 400)   # no text
        bad = self.client.post(url, {**data, "name": "قالب تاني", "category": "junk"}).json()
        self.assertEqual(bad["category"], "OTHER")
        self.client.force_login(reception)
        self.assertEqual(self.client.post(url, {**data, "name": "من الاستقبال"}).status_code, 403)


class ComplaintAreaListTests(TestCase):
    """Registration: four new general diagnoses; «أخرى» + a written type lists it from then on;
    the labs / imaging part is optional (folded)."""

    @classmethod
    def setUpTestData(cls):
        cls.doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR)
        cls.reception = User.objects.create_user("rec", password="x", role=User.Role.RECEPTION)

    def register(self, **data):
        self.client.force_login(self.reception)
        return self.client.post(reverse("patients:create"), {"first_visit": "", **data})

    def test_new_areas_other_type_and_optional_uploads(self):
        from .models import ExtraComplaintArea
        self.client.force_login(self.reception)
        page = self.client.get(reverse("patients:create"))
        for label in ("أورام الرحم", "أورام المبيض", "أورام الأنسجة الرخوة", "أورام الغدد الليمفاوية",
                      "أخرى… (اكتب النوع)", 'data-other="id_complaint_area_new"',
                      "مع المريض تحاليل أو أشعات؟ (اختياري)"):
            self.assertContains(page, label)
        self.assertEqual(self.register(full_name="مريضة رحم", complaint_area="UTERUS").status_code, 302)
        self.assertEqual(Patient.objects.get(full_name="مريضة رحم").get_complaint_area_display(), "أورام الرحم")
        # «أخرى» + a written type: stored as written and offered next time
        self.register(full_name="مريض جديد", complaint_area="OTHER", complaint_area_new="  ورم  بالخصية ")
        p = Patient.objects.get(full_name="مريض جديد")
        self.assertEqual((p.complaint_area, p.get_complaint_area_display()), ("ورم بالخصية", "ورم بالخصية"))
        self.assertTrue(ExtraComplaintArea.objects.filter(name="ورم بالخصية").exists())
        self.assertContains(self.client.get(reverse("patients:create")), '<option value="ورم بالخصية">')
        self.register(full_name="مريض تاني", complaint_area="ورم بالخصية")
        self.assertEqual(Patient.objects.get(full_name="مريض تاني").complaint_area, "ورم بالخصية")
        # a built-in name typed under «أخرى» uses the built-in code; «أخرى» with nothing written stays «أخرى»
        self.register(full_name="مريض تالت", complaint_area="OTHER", complaint_area_new="الثدي")
        self.register(full_name="مريض رابع", complaint_area="OTHER")
        self.assertEqual(Patient.objects.get(full_name="مريض تالت").complaint_area, "BREAST")
        self.assertEqual(Patient.objects.get(full_name="مريض رابع").complaint_area, "OTHER")
        self.assertEqual(ExtraComplaintArea.objects.count(), 1)
        # shown on the patient page
        self.client.force_login(self.doctor)
        self.assertContains(self.client.get(reverse("patients:detail", args=[p.pk])), "ورم بالخصية")

    def test_booking_a_new_caller_can_add_a_type(self):
        self.client.force_login(self.reception)
        when = (timezone.localtime() + timedelta(days=2)).replace(hour=11, minute=0)
        response = self.client.post(reverse("followups:create"), {
            "new_patient_name": "متصل جديد", "new_patient_phone": "01012345678",
            "new_patient_area": "OTHER", "new_patient_area_new": "كتلة بالإبط",
            "scheduled_at": when.strftime("%Y-%m-%dT%H:%M"), "visit_type": "EXAM", "doctor": self.doctor.pk})
        self.assertEqual(response.status_code, 302, response.content.decode()[:500])
        self.assertEqual(Patient.objects.get(full_name="متصل جديد").complaint_area, "كتلة بالإبط")

    def test_exam_sheet_has_the_same_groups_first(self):
        """The exam sheet's diagnosis list has the uterus/ovary and lymphoma groups; reception's
        general diagnosis puts its group first."""
        from .models import Diagnosis
        self.assertTrue(Diagnosis.objects.filter(category="GYN", name__icontains="Ovarian").exists())
        self.assertTrue(Diagnosis.objects.filter(category="LYMPH", name__icontains="Lymphoma").exists())
        self.client.force_login(self.doctor)
        for area, group in (("UTERUS", "أورام الرحم والمبيض"), ("OVARY", "أورام الرحم والمبيض"),
                            ("LYMPH", "أورام الغدد الليمفاوية"), ("SOFT_TISSUE", "الجلد والأنسجة الرخوة")):
            p = Patient.objects.create(full_name=f"مريض {area}", complaint_area=area)
            sheet = self.client.get(reverse("patients:detail", args=[p.pk]), {"tab": "exam"})
            self.assertContains(sheet, f'data-prefer="{group}"')


class PostOpVisitTests(TestCase):
    """«متابعة عملية»: the exam is «ما بعد <operation>» + optional notes, no improved/same/worse."""

    def test_postop_exam_is_operation_plus_notes(self):
        from decimal import Decimal
        from followups.models import FollowUp
        from surgeries.models import Surgery, SurgeryType
        doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR)
        p = make_patient(1)
        kind = SurgeryType.objects.create(name="استئصال جذري للثدي", default_price=Decimal("1"))
        Surgery.objects.create(patient=p, surgery_type=kind, lead_surgeon=doctor,
                               date=timezone.now() - timedelta(days=14), duration_minutes=90)
        FollowUp.objects.create(patient=p, doctor=doctor, scheduled_at=timezone.now(),
                                status="CHECKED_IN", visit_type="POSTOP")
        self.client.force_login(doctor)
        detail = reverse("patients:detail", args=[p.pk])
        sheet = self.client.get(detail, {"tab": "exam"})
        self.assertContains(sheet, 'value="استئصال جذري للثدي"')       # prefilled from the surgery
        self.assertContains(sheet, "ملاحظات (لو فيه)")
        base = {"visit_type": "POSTOP", "examined_on": timezone.localdate().isoformat(),
                "current_status": "UNDER_EVALUATION"}
        save = reverse("patients:exam-save", args=[p.pk])
        self.client.post(save, {**base, "postop_surgery": "استئصال جذري للثدي", "findings": "الجرح سليم"})
        exam = p.exams.get()
        self.assertEqual((exam.findings, exam.visit_type), ("ما بعد استئصال جذري للثدي\nالجرح سليم", "POSTOP"))
        # editing shows the operation and the notes apart, and saves them back the same way
        page = self.client.get(detail, {"tab": "exam", "edit": exam.pk}).content.decode()
        self.assertIn('value="استئصال جذري للثدي"', page)
        self.client.post(save, {**base, "edit": exam.pk, "postop_surgery": "استئصال جذري للثدي", "findings": ""})
        exam.refresh_from_db()
        self.assertEqual(exam.findings, "ما بعد استئصال جذري للثدي")
        # another visit type ignores the operation box
        q = make_patient(2)
        self.client.post(reverse("patients:exam-save", args=[q.pk]),
                         {**base, "visit_type": "REVISIT", "postop_surgery": "x", "findings": "تحسّن"})
        self.assertEqual(q.exams.get().findings, "تحسّن")

    def test_postop_visit_defaults_to_postop_followup_decision(self):
        from followups.models import FollowUp
        from .models import ClinicalExam
        doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR)
        p = make_patient(1)
        ClinicalExam.objects.create(patient=p, doctor=doctor, examined_at=timezone.now() - timedelta(days=30),
                                    surgical_decision="OPERATE", planned_procedure="استئصال المرارة")
        self.client.force_login(doctor)
        detail = reverse("patients:detail", args=[p.pk])
        # an ordinary revisit carries the last decision forward
        form = self.client.get(detail, {"tab": "exam"}).context["exam_form"]
        self.assertEqual(form.initial["surgical_decision"], "OPERATE")
        # a post-op visit starts on «متابعة ما بعد العملية», without the old planned operation
        FollowUp.objects.create(patient=p, doctor=doctor, scheduled_at=timezone.now(),
                                status="CHECKED_IN", visit_type="POSTOP")
        page = self.client.get(detail, {"tab": "exam"})
        self.assertEqual(page.context["exam_form"].initial["surgical_decision"], "POSTOP_FOLLOWUP")
        self.assertEqual(page.context["exam_form"].initial["planned_procedure"], "")
        self.assertContains(page, "متابعة ما بعد العملية")
        self.client.post(reverse("patients:exam-save", args=[p.pk]), {
            "visit_type": "POSTOP", "examined_on": timezone.localdate().isoformat(),
            "current_status": "UNDER_EVALUATION", "postop_surgery": "استئصال المرارة",
            "surgical_decision": "POSTOP_FOLLOWUP"})
        self.assertEqual(p.current_decision.surgical_decision, "POSTOP_FOLLOWUP")


class MobileNumberTests(TestCase):
    """Registration, edit and new-caller booking accept only an Egyptian mobile (or nothing)."""

    def test_clean_mobile_and_registration(self):
        from django import forms as djforms
        from .forms import clean_mobile
        for raw, expected in (("010 1234 5678", "01012345678"), ("+20 11 2345 6789", "01123456789"),
                              ("00201512345678", "01512345678"), ("٠١٢٣٤٥٦٧٨٩٠", "01234567890"),
                              ("1012345678", "01012345678"), ("", "")):
            self.assertEqual(clean_mobile(raw), expected)
        for bad in ("01", "0", "0000000000", "0124935133", "0111009897128", "01312345678"):
            with self.assertRaises(djforms.ValidationError):
                clean_mobile(bad)
        reception = User.objects.create_user("rec", password="x", role=User.Role.RECEPTION)
        self.client.force_login(reception)
        bad = self.client.post(reverse("patients:create"), {"full_name": "مريض رقمه غلط", "phone": "0000000000"})
        self.assertEqual(bad.status_code, 200)
        self.assertContains(bad, "رقم الموبايل لازم يكون 11 رقم")
        self.client.post(reverse("patients:create"), {"full_name": "مريض رقمه صح", "phone": "010-1234-5678"})
        self.assertEqual(Patient.objects.get(full_name="مريض رقمه صح").phone, "01012345678")


class ExamChoicesListTests(TestCase):
    """Findings phrase list and requested tests grouped by diagnosis group."""

    @classmethod
    def setUpTestData(cls):
        cls.doc = User.objects.create_user("chdoc", password="x", role=User.Role.DOCTOR)

    def test_findings_seeded_by_group(self):
        from .models import HistoryPhrase
        for cat, text in [("BREAST", "no palpable masses"), ("ANORECTAL", "4th degree piles"),
                          ("ENDOCRINE", "thyroid nodule")]:
            self.assertTrue(HistoryPhrase.objects.filter(field="findings", category=cat, text=text,
                                                         is_seed=True).exists(), text)

    def test_requested_tests_have_groups(self):
        from .models import HistoryPhrase
        self.assertTrue(HistoryPhrase.objects.filter(field="requested_tests", category="BREAST",
                                                     text="core biopsy").exists())
        self.assertTrue(HistoryPhrase.objects.filter(field="requested_tests", text="FNAC", category="").exists())

    def test_learn_keeps_group_for_findings(self):
        from .models import HistoryPhrase
        from .phrases import learn
        learn("findings", "", "wound ok", category="BREAST")
        learn("findings", "", "wound ok", category="BREAST")
        self.assertEqual(HistoryPhrase.objects.get(field="findings", text="wound ok").category, "BREAST")

    def test_learn_no_group_for_chronic(self):
        from .models import HistoryPhrase
        from .phrases import learn
        learn("chronic_diseases", "", "ربو مزمن", category="BREAST")
        self.assertEqual(HistoryPhrase.objects.get(field="chronic_diseases", text="ربو مزمن").category, "")

    def test_phrase_add_findings_with_group(self):
        self.client.force_login(self.doc)
        r = self.client.post(reverse("patients:phrase-add"),
                             {"field": "findings", "text": "hard mass", "category": "BREAST"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["category"], "BREAST")

    # --- the sheet form uses the lists and learns them ---
    BREAST_DX = "سرطان الثدي - Breast carcinoma"

    def _post(self, p, **extra):
        data = {"examined_on": timezone.localdate().isoformat(), "current_status": "UNDER_EVALUATION",
                "tumor_type": self.BREAST_DX, **extra}
        return self.client.post(reverse("patients:exam-save", args=[p.pk]), data)

    def test_sheet_has_findings_picker(self):
        p = make_patient(11)
        self.client.force_login(self.doc)
        html = self.client.get(reverse("patients:detail", args=[p.pk]), {"tab": "exam"}).content.decode()
        self.assertIn('data-field="findings"', html)
        import re
        for box in ("id_findings", "id_present_history"):
            tag = re.search(r'<textarea[^>]*id="%s"[^>]*>' % box, html).group(0)
            self.assertIn('rows="2"', tag, box)

    def test_save_learns_findings_with_group(self):
        from .models import HistoryPhrase
        p = make_patient(12)
        self.client.force_login(self.doc)
        self._post(p, findings="hard mass, fixed")
        phrase = HistoryPhrase.objects.get(field="findings", text="hard mass")
        self.assertEqual((phrase.category, phrase.uses), ("BREAST", 1))

    def test_edit_counts_only_new_findings(self):
        from .models import HistoryPhrase
        p = make_patient(13)
        self.client.force_login(self.doc)
        self._post(p, findings="hard mass, fixed")
        exam = p.exams.get()
        self._post(p, edit=exam.pk, findings="hard mass, fixed, skin dimpling")
        self.assertEqual(HistoryPhrase.objects.get(field="findings", text="hard mass").uses, 1)
        self.assertEqual(HistoryPhrase.objects.get(field="findings", text="skin dimpling").uses, 1)

    def test_postop_line_not_learned(self):
        from .forms import POSTOP_PREFIX
        from .models import HistoryPhrase
        p = make_patient(14)
        self.client.force_login(self.doc)
        self._post(p, visit_type="POSTOP", postop_surgery="استئصال المرارة", findings="wound healthy")
        self.assertFalse(HistoryPhrase.objects.filter(field="findings", text__startswith=POSTOP_PREFIX).exists())
        self.assertTrue(HistoryPhrase.objects.filter(field="findings", text="wound healthy").exists())

    def test_requested_tests_learn_group(self):
        from .models import HistoryPhrase
        p = make_patient(15)
        self.client.force_login(self.doc)
        self._post(p, requested_tests="Bone scan")
        self.assertEqual(HistoryPhrase.objects.get(field="requested_tests", text="Bone scan").category, "BREAST")
