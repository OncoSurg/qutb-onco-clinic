from datetime import date
from unittest import mock

from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from billing.models import Invoice, InvoiceItem
from .models import Patient, next_file_number


def make_patient(n, **extra):
    return Patient.objects.create(full_name=f"مريض {n}", national_id=f"2900101{n:07d}",
                                  birth_date=date(1990, 1, 1), gender="M", phone=f"0100000{n:04d}", **extra)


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
