import io
import tempfile
from datetime import date, timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from dashboard.stats import build_stats
from billing.reports import parse_period
from patients.models import Patient, PatientAttachment
from .models import Surgery, SurgeryType

R = User.Role


def scan(name="path.jpg"):
    return SimpleUploadedFile(name, b"\xff\xd8\xff fake jpeg", content_type="image/jpeg")


class HospitalServicePathologyTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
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
        cls.doctor = User.objects.create_user("doc", password="x", role=R.DOCTOR, first_name="د. أحمد")
        cls.reception = User.objects.create_user("rec", password="x", role=R.RECEPTION)
        cls.accountant = User.objects.create_user("acc", password="x", role=R.ACCOUNTANT)
        cls.patient = Patient.objects.create(
            full_name="مريضة العينة", national_id="29001011234567", birth_date=date(1990, 1, 1),
            gender="F", phone="01011112222", tumor_type="سرطان الثدي - Breast carcinoma",
        )
        cls.stype = SurgeryType.objects.create(name="استئصال ورم بالثدي", default_price=Decimal("20000"))

    def make_surgery(self, **extra):
        return Surgery.objects.create(
            patient=self.patient, surgery_type=self.stype, date=timezone.now() - timedelta(days=3),
            lead_surgeon=self.doctor, anesthesia_type="GENERAL", duration_minutes=90, **extra,
        )

    def test_doctor_records_hospital_service_type_and_specimen(self):
        self.client.force_login(self.doctor)
        when = timezone.localtime(timezone.now() - timedelta(days=1))
        response = self.client.post(reverse("surgeries:create"), {
            "patient": self.patient.pk, "surgery_type": self.stype.pk, "date": when.strftime("%Y-%m-%dT%H:%M"),
            "duration_minutes": 90, "anesthesia_type": "GENERAL", "lead_surgeon": self.doctor.pk,
            "hospital": "مستشفى بني سويف التخصصي", "service_type": "GOV_INSURANCE", "pathology_sent": "on",
        })
        self.assertEqual(response.status_code, 302)
        s = Surgery.objects.get()
        self.assertEqual((s.hospital, s.service_type, s.pathology_sent), ("مستشفى بني سويف التخصصي", "GOV_INSURANCE", True))
        self.assertTrue(s.pathology_pending)
        page = self.client.get(reverse("surgeries:detail", args=[s.pk])).content.decode()
        for text in ("مستشفى بني سويف التخصصي", "تأمين حكومي", "عينة باثولوجي نشطة"):
            self.assertIn(text, page)
        listing = self.client.get(reverse("surgeries:list"), {"pathology": "pending"}).content.decode()
        self.assertIn("مريضة العينة", listing)

    def test_reception_uploads_result_and_it_opens_from_the_chip(self):
        s = self.make_surgery(pathology_sent=True)
        self.client.force_login(self.reception)
        response = self.client.post(reverse("surgeries:pathology-upload", args=[s.pk]), {
            "files": [scan("p1.jpg"), scan("p2.jpg")], "source": "WHATSAPP", "test_date": "2026-09-20",
        })
        self.assertEqual(response.status_code, 302)
        files = list(s.pathology_files.order_by("pk"))
        self.assertEqual(len(files), 2)
        self.assertTrue(all(a.attachment_type == "PATHOLOGY" and a.source == "WHATSAPP" for a in files))
        s.refresh_from_db()
        self.assertFalse(s.pathology_pending)
        # the patient file shows "result ready" linking to the report, which reception may open
        page = self.client.get(reverse("patients:detail", args=[self.patient.pk])).content.decode()
        self.assertIn("نتيجة الباثولوجي (2)", page)
        self.assertIn(files[0].file.url, page)
        response = self.client.get(files[0].file.url)
        self.assertEqual(response.status_code, 200)
        response.close()  # release the file (Windows keeps it locked otherwise)

    def test_pathology_report_uploaded_on_patient_file_links_to_active_specimen(self):
        old = self.make_surgery(pathology_sent=True)
        old.date = timezone.now() - timedelta(days=60)
        old.save()
        recent = self.make_surgery(pathology_sent=True)
        self.client.force_login(self.reception)
        self.client.post(reverse("patients:attachment-upload", args=[self.patient.pk]), {
            "files": [scan()], "attachment_type": "PATHOLOGY", "source": "WHATSAPP", "back_tab": "attachments",
        })
        self.assertEqual(recent.pathology_files.count(), 1)   # the latest one still waiting
        self.assertEqual(old.pathology_files.count(), 0)
        # a lab result is never taken for a pathology result
        self.client.post(reverse("patients:attachment-upload", args=[self.patient.pk]), {
            "files": [scan("cbc.jpg")], "attachment_type": "LAB", "source": "CLINIC", "back_tab": "attachments",
        })
        self.assertEqual(old.pathology_files.count(), 0)

    def test_link_existing_report_and_validation(self):
        s = self.make_surgery(pathology_sent=True)
        report = PatientAttachment.objects.create(patient=self.patient, attachment_type="PATHOLOGY",
                                                  title="تقرير قديم", file=scan())
        self.client.force_login(self.doctor)
        url = reverse("surgeries:pathology-upload", args=[s.pk])
        self.client.post(url, {"source": "CLINIC"})  # nothing chosen
        self.assertEqual(s.pathology_files.count(), 0)
        self.client.post(url, {"source": "CLINIC", "existing": [report.pk]})
        self.assertEqual(list(s.pathology_files.all()), [report])

    def test_accountant_cannot_upload_or_see_pathology(self):
        s = self.make_surgery(pathology_sent=True)
        self.client.force_login(self.accountant)
        self.assertEqual(self.client.post(reverse("surgeries:pathology-upload", args=[s.pk]),
                                          {"files": [scan()], "source": "CLINIC"}).status_code, 403)
        page = self.client.get(reverse("patients:detail", args=[self.patient.pk])).content.decode()
        self.assertNotIn("باثولوجي", page)

    def test_statistics_by_hospital_and_service_type(self):
        self.make_surgery(hospital="مستشفى الواسطى المركزي", service_type="PRIVATE")
        self.make_surgery(hospital="مستشفى الواسطى المركزي", service_type="PRIVATE_INSURANCE")
        stats = build_stats(parse_period({"period": "all"}))["surgeries"]
        self.assertEqual(stats["by_hospital"][0]["label"], "مستشفى الواسطى المركزي")
        self.assertEqual(stats["by_hospital"][0]["count"], 2)
        self.assertEqual({r["label"] for r in stats["by_service"]}, {"خاص", "تأمين خاص"})


    def test_report_stored_once_and_shown_on_exam_sheet_and_medical_file(self):
        """The report is stored once (patient attachment) and shown where the pathology data is written."""
        s = self.make_surgery(pathology_sent=True)
        self.client.force_login(self.reception)
        self.client.post(reverse("surgeries:pathology-upload", args=[s.pk]), {"files": [scan("rep.jpg")], "source": "CLINIC"})
        report = s.pathology_files.get()
        self.assertEqual(report.attachment_type, "PATHOLOGY")    # the same file the patient file lists
        self.client.force_login(self.doctor)
        sheet = self.client.get(reverse("patients:detail", args=[self.patient.pk]), {"tab": "exam"}).content.decode()
        self.assertIn("تقارير الباثولوجي", sheet)
        self.assertIn(report.file.url, sheet)
        self.assertIn("لسه النوع النسيجي ما اتسجّلش", sheet)
        overview = self.client.get(reverse("patients:detail", args=[self.patient.pk]), {"tab": "overview"}).content.decode()
        self.assertIn(report.file.url, overview)
        page = self.client.get(reverse("surgeries:detail", args=[s.pk])).content.decode()
        self.assertIn("سجّل النوع النسيجي والمستقبلات في ورقة الكشف", page)


class LogbookImportTests(TestCase):
    """Surgeries imported from a phone logbook's Excel / CSV export."""

    @classmethod
    def setUpTestData(cls):
        cls.doctor = User.objects.create_user("doc", password="x", role=R.DOCTOR, first_name="د. ياسر")
        cls.reception = User.objects.create_user("rec", password="x", role=R.RECEPTION)
        cls.known = Patient.objects.create(full_name="مريض موجود", phone="01011112222")
        cls.lap = SurgeryType.objects.create(name="Laparoscopic cholecystectomy", default_price=Decimal("15000"))

    def xlsx(self, rows):
        from openpyxl import Workbook
        wb = Workbook()
        for row in rows:
            wb.active.append(row)
        out = io.BytesIO()
        wb.save(out)
        return SimpleUploadedFile("logbook.xlsx", out.getvalue())

    def upload(self, f):
        self.client.force_login(self.doctor)
        return self.client.post(reverse("surgeries:import"), {"file": f})

    def test_excel_import_end_to_end(self):
        from datetime import datetime
        rows = [["Date", "Patient Name", "Mobile", "Procedure", "Hospital", "Anesthesia", "Duration", "Notes"],
                [datetime(2025, 3, 10, 0, 0), "مريض موجود", "01011112222", "Laparoscopic cholecystectomy",
                 "مستشفى بني سويف التخصصي", "General", 75, "سهلة"],
                ["15/04/2025", "مريض جديد", "01233334444", "Inguinal hernia repair (mesh)", "", "spinal", "", ""],
                ["", "بدون تاريخ", "", "Appendectomy", "", "", "", ""],
                ["15/04/2025", "مريض جديد", "01233334444", "Inguinal hernia repair (mesh)", "", "", "", ""]]
        response = self.upload(self.xlsx(rows))
        self.assertRedirects(response, reverse("surgeries:import-review"))
        page = self.client.get(reverse("surgeries:import-review"))
        self.assertEqual(page.context["ok_count"], 2)
        problems = [r["problem"] for r in page.context["preview"]]
        self.assertEqual(problems, ["", "", "مفيش تاريخ", "مكررة في الملف"])
        html = page.content.decode()
        self.assertIn("ملف جديد", html)
        self.assertIn("نوع جديد", html)
        # import everything that is ready; past surgeries marked done
        post = {f"col_{f}": "" if c is None else str(c) for f, c in self.client.session["surgery_import"]["mapping"].items()}
        response = self.client.post(reverse("surgeries:import-review"),
                                    {**post, "action": "import", "row": ["2", "3"], "mark_done": "on"})
        self.assertEqual(response.status_code, 302)
        lap = Surgery.objects.get(surgery_type=self.lap)
        self.assertEqual((lap.patient, lap.hospital, lap.duration_minutes, lap.anesthesia_type, lap.outcome,
                          lap.lead_surgeon), (self.known, "مستشفى بني سويف التخصصي", 75, "GENERAL", "ناجحة", self.doctor))
        hernia = Surgery.objects.get(surgery_type__name="Inguinal hernia repair (mesh)")
        self.assertEqual((hernia.anesthesia_type, hernia.duration_minutes), ("REGIONAL", 0))
        new = hernia.patient
        self.assertEqual((new.full_name, new.phone, new.registered_on.isoformat(), new.file_number),
                         ("مريض جديد", "01233334444", "2025-04-15", "25-4-0001"))
        self.assertEqual(SurgeryType.objects.get(name="Inguinal hernia repair (mesh)").default_price, 0)
        self.assertNotIn("surgery_import", self.client.session)
        # importing the same file again finds them already on file
        self.upload(self.xlsx(rows))
        page = self.client.get(reverse("surgeries:import-review"))
        self.assertEqual(page.context["ok_count"], 0)
        self.assertIn("متسجّلة قبل كده", [r["problem"] for r in page.context["preview"]])

    def test_arabic_csv_with_manual_mapping(self):
        text = "التاريخ;الاسم;العملية;ملاحظات\n2025-06-01;سيدة بالسن;استئصال ورم دهني;موضعي\n"
        self.upload(SimpleUploadedFile("log.csv", text.encode("utf-8-sig")))
        page = self.client.get(reverse("surgeries:import-review"))
        mapping = self.client.session["surgery_import"]["mapping"]
        self.assertEqual((mapping["date"], mapping["patient"], mapping["procedure"]), (0, 1, 2))
        self.assertEqual(page.context["ok_count"], 1)
        # unset the procedure column: the review asks for it, nothing is imported
        post = {"col_date": "0", "col_patient": "1", "col_procedure": "", "action": "remap"}
        page = self.client.post(reverse("surgeries:import-review"), post)
        self.assertIn("اسم العملية *", page.context["missing"])

    def test_bad_files_and_access(self):
        self.assertIn("الصيغة القديمة", self.upload(SimpleUploadedFile("old.xls", b"x")).content.decode())
        self.assertIn("فاضي", self.upload(self.xlsx([["Date", "Procedure"]])).content.decode())
        self.client.force_login(self.reception)
        self.assertEqual(self.client.get(reverse("surgeries:import")).status_code, 403)


    def test_names_written_differently_link_to_the_existing_file(self):
        """«أحمد عبد الله» in the logbook goes to the file «احمد عبدالله» (sure match, linked); a
        triple vs quadruple name is proposed for review; the user can choose another file or a new one."""
        from datetime import datetime
        ahmed = Patient.objects.create(full_name="احمد عبدالله السيد", phone="")
        mona = Patient.objects.create(full_name="منى محمد حسن علي", phone="")
        rows = [["Date", "Patient", "Procedure"],
                [datetime(2025, 5, 1), "أحمد عبد الله السيد", "Laparoscopic cholecystectomy"],
                [datetime(2025, 5, 2), "منى محمد حسن", "Laparoscopic cholecystectomy"],
                [datetime(2025, 5, 3), "كريم جديد خالص", "Laparoscopic cholecystectomy"],
                [datetime(2025, 5, 4), "كريم جديد خالص", "Mastectomy"]]
        self.upload(self.xlsx(rows))
        page = self.client.get(reverse("surgeries:import-review"))
        preview = page.context["preview"]
        self.assertEqual([r["patient_obj"] for r in preview], [ahmed, mona, None, None])
        self.assertEqual([r["review"] for r in preview], [False, True, False, False])
        self.assertEqual(page.context["review_count"], 1)
        # the user says the second one is a different person (new file), and imports
        post = {f"col_{f}": "" if c is None else str(c) for f, c in self.client.session["surgery_import"]["mapping"].items()}
        self.client.post(reverse("surgeries:import-review"),
                         {**post, "action": "import", "row": ["2", "3", "4", "5"], "match_3": "new"})
        self.assertEqual(ahmed.surgeries.count(), 1)
        self.assertEqual(mona.surgeries.count(), 0)
        self.assertEqual(Patient.objects.filter(full_name="منى محمد حسن").count(), 1)
        self.assertEqual(Patient.objects.filter(full_name="كريم جديد خالص").count(), 1)  # one file for 2 rows
        self.assertEqual(Patient.objects.get(full_name="كريم جديد خالص").surgeries.count(), 2)



class ImportColumnsAndDatesTests(TestCase):
    def test_patient_id_is_the_file_number_and_dates_month_first(self):
        from .importer import detect_date_order, guess_mapping, parse_date
        m = guess_mapping(["Date", "Patient ID", "Patient Name", "Procedure", "Hospital"])
        self.assertEqual((m["file_number"], m["patient"], m["hospital"]), (1, 2, 4))
        m = guess_mapping(["التاريخ", "الاسم", "العملية"])
        self.assertEqual((m["date"], m["patient"], m["procedure"]), (0, 1, 2))
        order = detect_date_order(["03/10/2025", "10/25/2025"])
        self.assertEqual(order, "mdy")
        self.assertEqual(parse_date("03/10/2025", order).date().isoformat(), "2025-03-10")
        self.assertEqual(detect_date_order(["25/10/2025", "03/10/2025"]), "dmy")
        self.assertEqual(parse_date("03/10/2025").date().isoformat(), "2025-10-03")


class SurgeryListLayoutTests(TestCase):
    """The list never opens empty: upcoming when something is booked, else past. The surgeon filter
    shows only with more than one surgeon, the specimens tab only while a result is awaited."""

    def test_default_period_and_hidden_filters(self):
        doctor = User.objects.create_user("doc", password="x", role=R.DOCTOR)
        kind = SurgeryType.objects.create(name="استئصال ورم", default_price=Decimal("1000"))
        patient = Patient.objects.create(full_name="مريض عملية")
        Surgery.objects.create(patient=patient, surgery_type=kind, lead_surgeon=doctor,
                               date=timezone.now() - timedelta(days=5), duration_minutes=30)
        self.client.force_login(doctor)
        url = reverse("surgeries:list")
        page = self.client.get(url)
        self.assertEqual((page.context["period"], page.context["page"].paginator.count), ("past", 1))
        self.assertNotContains(page, "كل الجراحين")
        self.assertNotContains(page, "عينات بانتظار النتيجة")
        self.assertContains(page, "استيراد من Excel")
        Surgery.objects.create(patient=patient, surgery_type=kind, lead_surgeon=doctor,
                               date=timezone.now() + timedelta(days=3), duration_minutes=30)
        User.objects.create_user("doc2", password="x", role=R.DOCTOR)
        page = self.client.get(url)
        self.assertEqual(page.context["period"], "upcoming")
        self.assertContains(page, "كل الجراحين")
        self.assertEqual(self.client.get(url, {"period": "past"}).context["period"], "past")


class FreeTextOutcomeTests(TestCase):
    """The surgery result is the doctor's own words, shown as written."""

    def test_outcome_written_freely_and_shown(self):
        doctor = User.objects.create_user("doc", password="x", role=R.DOCTOR)
        kind = SurgeryType.objects.create(name="استئصال جذري للثدي", default_price=Decimal("1"))
        patient = Patient.objects.create(full_name="مريضة")
        s = Surgery.objects.create(patient=patient, surgery_type=kind, lead_surgeon=doctor,
                                   date=timezone.now() - timedelta(days=2), duration_minutes=120)
        self.client.force_login(doctor)
        detail = reverse("surgeries:detail", args=[s.pk])
        self.assertContains(self.client.get(detail), "لم تُسجَّل نتيجتها بعد")
        self.assertContains(self.client.get(reverse("surgeries:update", args=[s.pk])), "<textarea")
        s.outcome = "تمت بنجاح، استئصال كامل بهوامش سليمة\nدرنقة واحدة"
        s.save()
        page = self.client.get(detail)
        self.assertContains(page, "تمت بنجاح، استئصال كامل بهوامش سليمة<br>درنقة واحدة")
        self.assertNotContains(page, "لم تُسجَّل نتيجتها بعد")
        self.assertContains(self.client.get(reverse("surgeries:list"), {"period": "past"}), "تمت بنجاح")
        self.assertEqual(build_stats(parse_period({"period": "all"}))["surgeries"]["by_outcome"][0]["label"],
                         "سُجّلت النتيجة")


class WaitingForSurgeryTests(TestCase):
    """«مستنيين عملية»: the latest decision is «عملية» and no surgery since that exam."""

    def test_list_follows_decision_and_surgery(self):
        from patients.models import ClinicalExam
        doctor = User.objects.create_user("doc", password="x", role=R.DOCTOR)
        kind = SurgeryType.objects.create(name="استئصال ورم بالثدي", default_price=Decimal("1"))
        waiting = Patient.objects.create(full_name="مستني")
        done = Patient.objects.create(full_name="اتعمله")
        changed = Patient.objects.create(full_name="غيّر رأيه")
        ago = timezone.now() - timedelta(days=10)
        for p in (waiting, done, changed):
            ClinicalExam.objects.create(patient=p, doctor=doctor, examined_at=ago, surgical_decision="OPERATE",
                                        planned_procedure="استئصال ورم بالثدي")
        ClinicalExam.objects.create(patient=changed, doctor=doctor, examined_at=ago + timedelta(days=2),
                                    surgical_decision="NO_SURGERY")
        Surgery.objects.create(patient=done, surgery_type=kind, lead_surgeon=doctor,
                               date=ago + timedelta(days=5), duration_minutes=60)
        self.client.force_login(doctor)
        page = self.client.get(reverse("surgeries:list"), {"waiting": "1"})
        self.assertEqual([r["patient"].full_name for r in page.context["waiting_rows"]], ["مستني"])
        self.assertEqual(page.context["waiting_rows"][0]["days"], 10)
        self.assertContains(page, f"?patient={waiting.pk}&amp;type={kind.pk}")
        self.assertContains(self.client.get(reverse("surgeries:list")), "مستنيين عملية")
