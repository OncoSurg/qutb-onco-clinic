from datetime import date, datetime
from unittest import mock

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
    def test_year_prefix_and_serial(self):
        year = timezone.localdate().year % 100
        first, second = make_patient(1), make_patient(2)
        self.assertEqual(first.file_number, f"{year:02d}-0001")
        self.assertEqual(second.file_number, f"{year:02d}-0002")

    def test_serial_restarts_each_year(self):
        make_patient(1, file_number="26-0041")
        self.assertEqual(next_file_number(on=date(2026, 12, 31)), "26-0042")
        self.assertEqual(next_file_number(on=date(2027, 1, 1)), "27-0001")

    def test_serial_beyond_9999(self):
        make_patient(1, file_number="26-9999")
        make_patient(2, file_number="26-10000")
        self.assertEqual(next_file_number(on=date(2026, 6, 1)), "26-10001")

    def test_number_taken_meanwhile_takes_the_next_one(self):
        # Simulate another receptionist saving the same number between our check and our save
        make_patient(1, file_number="26-0001")
        with mock.patch("patients.models.next_file_number", side_effect=["26-0001", "26-0002"]):
            p = make_patient(2)
        self.assertEqual(p.file_number, "26-0002")

    def test_duplicate_national_id_still_rejected(self):
        make_patient(1)
        from django.db import IntegrityError
        with self.assertRaises(IntegrityError):
            Patient.objects.create(full_name="x", national_id=Patient.objects.get().national_id,
                                   birth_date=date(1990, 1, 1), gender="M", phone="0100")


class FileNumberDisplayTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user("adm", password="x", role=User.Role.ADMIN)
        cls.patient = make_patient(7, file_number="26-0007")
        inv = Invoice.objects.create(patient=cls.patient)
        InvoiceItem.objects.create(invoice=inv, item_type="CONSULTATION", description="كشف", unit_price=300)

    def setUp(self):
        self.client.force_login(self.admin)

    def test_search_without_dash(self):
        for url in (reverse("patients:list"), reverse("billing:list") + "?status=all"):
            with self.subTest(url=url):
                page = self.client.get(url, {"q": "260007"}).content.decode()
                self.assertIn("مريض 7", page)

    def test_separate_columns_in_tables(self):
        for url in (reverse("patients:list"), reverse("billing:list") + "?status=all"):
            with self.subTest(url=url):
                page = self.client.get(url).content.decode()
                self.assertIn("<th>رقم الملف</th>", page)
                self.assertIn("<th>التليفون</th>", page)
                # each value alone in its own cell
                self.assertRegex(page, r'<td class="num[^"]*">26-0007</td>')
                self.assertRegex(page, r'<td class="num[^"]*">01000000007</td>')

    def test_register_page_shows_next_number(self):
        year = timezone.localdate().year % 100
        page = self.client.get(reverse("patients:create")).content.decode()
        self.assertIn(f"{year:02d}-0001" if year != 26 else "26-0008", page)
