from datetime import date, datetime, time
from decimal import Decimal
from io import BytesIO

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from accounts.models import User
from patients.models import Patient
from .models import Invoice, InvoiceItem, Payment
from .reports import build_report, parse_period


def at(d, h=10):
    return timezone.make_aware(datetime.combine(d, time(h, 0)))


class FinancialReportTests(TestCase):
    """September 2026: invoice A (10,000 surgery + 2,000 anesthesiologist + 500 supplies) paid 7,000 cash
    + 3,000 transfer; invoice B (300 consultation) unpaid. August: invoice C paid in September (1,000)."""

    @classmethod
    def setUpTestData(cls):
        cls.accountant = User.objects.create_user("acc", password="x", role=User.Role.ACCOUNTANT)
        cls.reception = User.objects.create_user("rec", password="x", role=User.Role.RECEPTION)
        cls.patient = Patient.objects.create(
            full_name="سامي فؤاد", national_id="28001011234500", birth_date=date(1980, 1, 1),
            gender="M", phone="01234567890",
        )

        def invoice(created, items):
            inv = Invoice.objects.create(patient=cls.patient)
            Invoice.objects.filter(pk=inv.pk).update(created_at=at(created))
            for item_type, price, payee in items:
                InvoiceItem.objects.create(invoice=inv, item_type=item_type, description=item_type,
                                           unit_price=Decimal(price), payee=payee)
            return inv

        def pay(inv, when, amount, method):
            p = Payment.objects.create(invoice=inv, amount=Decimal(amount), method=method)
            Payment.objects.filter(pk=p.pk).update(paid_at=at(when))
            inv.refresh_payment_totals()

        cls.a = invoice(date(2026, 9, 5), [("SURGERY", "10000", ""), ("ANESTHESIOLOGIST", "2000", "د. سامي"),
                                           ("SUPPLIES", "500", "شركة الشفاء")])
        cls.b = invoice(date(2026, 9, 20), [("CONSULTATION", "300", "")])
        cls.c = invoice(date(2026, 8, 30), [("CONSULTATION", "1000", "")])
        pay(cls.a, date(2026, 9, 5), "7000", "CASH")
        pay(cls.a, date(2026, 9, 12), "3000", "TRANSFER")
        pay(cls.c, date(2026, 9, 1), "1000", "CASH")

    def report(self, **params):
        return build_report(parse_period(params))

    def test_month_summary(self):
        r = self.report(period="month", month="2026-09")
        s = r["summary"]
        self.assertEqual(s["collected"], Decimal("11000"))        # by payment date, incl. August invoice
        self.assertEqual(s["payments_count"], 3)
        self.assertEqual(s["invoiced"], Decimal("12800"))         # A + B, not C (August)
        self.assertEqual(s["invoices_count"], 2)
        self.assertEqual(s["owed_to_others"], Decimal("2500"))
        self.assertEqual(s["clinic_net_invoiced"], Decimal("10300"))
        self.assertEqual(s["outstanding_all"], Decimal("2800"))   # A: 2,500 left, B: 300

    def test_breakdowns(self):
        r = self.report(period="month", month="2026-09")
        methods = {m["label"]: m["amount"] for m in r["by_method"]}
        self.assertEqual(methods, {"نقدي": Decimal("8000"), "تحويل بنكي": Decimal("3000")})
        payees = {(p["type"], p["payee"]): p["amount"] for p in r["payees"]}
        self.assertEqual(payees, {("أتعاب طبيب التخدير", "د. سامي"): Decimal("2000"),
                                  ("شراء مستلزمات طبية", "شركة الشفاء"): Decimal("500")})
        self.assertEqual(len(r["timeline"]), 30)
        day5 = next(t for t in r["timeline"] if t["label"] == "2026-09-05")
        self.assertEqual((day5["invoices"], day5["invoiced"], day5["collected"]), (1, Decimal("12500"), Decimal("7000")))

    def test_single_day_and_long_range(self):
        day = self.report(period="day", date="2026-09-12")["summary"]
        self.assertEqual((day["collected"], day["invoiced"]), (Decimal("3000"), Decimal("0")))
        long = self.report(period="range", **{"from": "2026-12-31", "to": "2026-08-01"})  # swapped on purpose
        self.assertTrue(long["timeline_monthly"])
        self.assertEqual(long["summary"]["collected"], Decimal("11000"))
        self.assertEqual(long["summary"]["invoiced"], Decimal("13800"))

    def test_invalid_period_falls_back_to_this_month(self):
        p = parse_period({"period": "month", "month": "2026-13"})
        self.assertEqual(p.start, timezone.localdate().replace(day=1))

    def test_page_and_excel_for_accountant(self):
        self.client.force_login(self.accountant)
        page = self.client.get(reverse("billing:report"), {"period": "month", "month": "2026-09"}).content.decode()
        for text in ("11,000", "12,800", "د. سامي", "سامي فؤاد", "01234567890", self.patient.file_number):
            self.assertIn(text, page)

        response = self.client.get(reverse("billing:report-excel"), {"period": "month", "month": "2026-09"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("qutb-financial-report-2026-09.xlsx", response["Content-Disposition"])
        wb = load_workbook(BytesIO(response.content))
        self.assertEqual(wb.sheetnames, ["الملخص", "طرق الدفع", "حسب البند", "مستحقات الغير",
                                         "الحركة", "سجل الدفعات", "فواتير مفتوحة"])
        self.assertTrue(wb["الملخص"].sheet_view.rightToLeft)
        payments = [[c.value for c in row] for row in wb["سجل الدفعات"].iter_rows(min_row=5)]
        self.assertIn(["سامي فؤاد", self.patient.file_number, "01234567890"], [row[2:5] for row in payments])

    def test_reception_has_no_access(self):
        self.client.force_login(self.reception)
        self.assertEqual(self.client.get(reverse("billing:report")).status_code, 403)
        self.assertEqual(self.client.get(reverse("billing:report-excel")).status_code, 403)
