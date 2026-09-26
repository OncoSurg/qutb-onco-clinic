from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from billing.models import Invoice, InvoiceItem
from followups.models import FollowUp
from patients.models import Patient
from surgeries.models import Surgery, SurgeryType
from .models import User

R = User.Role


class RoleAccessTests(TestCase):
    """Every role opens every page; the response must match the capability table."""

    @classmethod
    def setUpTestData(cls):
        cls.users = {}
        for role in (R.ADMIN, R.DOCTOR, R.RECEPTION, R.ACCOUNTANT):
            cls.users[role] = User.objects.create_user(username=role.lower(), password="x", role=role)
        doctor = cls.users[R.DOCTOR]
        cls.patient = Patient.objects.create(
            full_name="مريض اختبار", national_id="29001011234567", birth_date=date(1990, 1, 1),
            gender="M", phone="01011112222", tumor_type="تشخيص سري",
        )
        stype = SurgeryType.objects.create(name="عملية اختبار", default_price=Decimal("1000"))
        cls.surgery = Surgery.objects.create(
            patient=cls.patient, surgery_type=stype, date=timezone.now() + timedelta(days=2),
            lead_surgeon=doctor, anesthesia_type="GENERAL", duration_minutes=60,
        )
        cls.followup = FollowUp.objects.create(
            patient=cls.patient, doctor=doctor, scheduled_at=timezone.now(), visit_notes="ملاحظة سرية",
        )
        cls.invoice = Invoice.objects.create(patient=cls.patient)
        InvoiceItem.objects.create(invoice=cls.invoice, item_type="SURGERY", description="x", unit_price=Decimal("1000"))

    def status_for(self, role, url):
        self.client.force_login(self.users[role])
        return self.client.get(url).status_code

    def test_page_access_matrix(self):
        p, s, f, i = self.patient.pk, self.surgery.pk, self.followup.pk, self.invoice.pk
        # url -> roles allowed (everyone else must get 403)
        matrix = {
            reverse("dashboard-home"): {R.ADMIN, R.DOCTOR, R.RECEPTION, R.ACCOUNTANT},
            reverse("patients:list"): {R.ADMIN, R.DOCTOR, R.RECEPTION, R.ACCOUNTANT},
            reverse("patients:detail", args=[p]): {R.ADMIN, R.DOCTOR, R.RECEPTION, R.ACCOUNTANT},
            reverse("patients:create"): {R.ADMIN, R.DOCTOR, R.RECEPTION},
            reverse("patients:update", args=[p]): {R.ADMIN, R.DOCTOR, R.RECEPTION},
            reverse("followups:schedule"): {R.ADMIN, R.DOCTOR, R.RECEPTION},
            reverse("followups:create"): {R.ADMIN, R.DOCTOR, R.RECEPTION},
            reverse("followups:update", args=[f]): {R.ADMIN, R.DOCTOR, R.RECEPTION},
            reverse("surgeries:list"): {R.ADMIN, R.DOCTOR, R.RECEPTION},
            reverse("surgeries:detail", args=[s]): {R.ADMIN, R.DOCTOR, R.RECEPTION},
            reverse("surgeries:create"): {R.ADMIN, R.DOCTOR},
            reverse("surgeries:update", args=[s]): {R.ADMIN, R.DOCTOR},
            reverse("billing:list"): {R.ADMIN, R.RECEPTION, R.ACCOUNTANT},
            reverse("billing:detail", args=[i]): {R.ADMIN, R.RECEPTION, R.ACCOUNTANT},
            reverse("billing:create"): {R.ADMIN, R.RECEPTION, R.ACCOUNTANT},
            reverse("billing:update", args=[i]): {R.ADMIN, R.ACCOUNTANT},
        }
        for url, allowed in matrix.items():
            for role in self.users:
                with self.subTest(url=url, role=role):
                    self.assertEqual(self.status_for(role, url), 200 if role in allowed else 403)

    def test_anonymous_redirected_to_login(self):
        response = self.client.get(reverse("patients:list"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response["Location"])

    def test_accountant_does_not_see_medical_data(self):
        self.client.force_login(self.users[R.ACCOUNTANT])
        page = self.client.get(reverse("patients:detail", args=[self.patient.pk])).content.decode()
        self.assertNotIn("تشخيص سري", page)
        self.assertIn("01011112222", page)
        # Searching by diagnosis must not reveal who has it
        found = self.client.get(reverse("patients:list"), {"q": "تشخيص سري"}).content.decode()
        self.assertNotIn("مريض اختبار", found)

    def test_reception_cannot_see_or_change_visit_notes(self):
        self.client.force_login(self.users[R.RECEPTION])
        url = reverse("followups:update", args=[self.followup.pk])
        self.assertNotIn("ملاحظة سرية", self.client.get(url).content.decode())
        local = timezone.localtime(self.followup.scheduled_at)
        self.client.post(url, {
            "patient": self.patient.pk, "doctor": self.users[R.DOCTOR].pk,
            "scheduled_at": local.strftime("%Y-%m-%dT%H:%M"), "status": "CHECKED_IN",
            "visit_notes": "محاولة تغيير",
        })
        self.followup.refresh_from_db()
        self.assertEqual(self.followup.status, "CHECKED_IN")
        self.assertEqual(self.followup.visit_notes, "ملاحظة سرية")

    def test_doctor_cannot_post_payment(self):
        self.client.force_login(self.users[R.DOCTOR])
        response = self.client.post(reverse("billing:payment-add", args=[self.invoice.pk]),
                                    {"amount": "100", "method": "CASH"})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(self.invoice.payments.exists())

    def test_patient_name_file_and_phone_on_every_list(self):
        self.client.force_login(self.users[R.ADMIN])
        for url in (reverse("patients:list"), reverse("billing:list") + "?status=all",
                    reverse("billing:detail", args=[self.invoice.pk]),
                    reverse("surgeries:list"), reverse("followups:schedule"),
                    reverse("followups:schedule") + "?view=week", reverse("dashboard-home")):
            with self.subTest(url=url):
                page = self.client.get(url).content.decode()
                for value in ("مريض اختبار", self.patient.file_number, "01011112222"):
                    self.assertIn(value, page)
