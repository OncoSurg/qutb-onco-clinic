from datetime import date, datetime, time, timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from patients.models import Patient
from .models import FollowUp
from .reminders import reminder_message, whatsapp_number


class WhatsappNumberTests(TestCase):
    def test_egyptian_mobile_formats(self):
        for raw in ("01012345678", "010 1234 5678", "+201012345678", "00201012345678",
                    "201012345678", "1012345678", "٠١٠١٢٣٤٥٦٧٨"):
            with self.subTest(raw=raw):
                self.assertEqual(whatsapp_number(raw), "201012345678")

    def test_all_egyptian_networks(self):
        for prefix in ("010", "011", "012", "015"):
            self.assertEqual(whatsapp_number(prefix + "12345678"), "2" + prefix + "12345678")

    def test_not_a_mobile(self):
        for raw in ("", "0822345678", "0223456789", "01312345678", "0101234567", "abc"):
            with self.subTest(raw=raw):
                self.assertIsNone(whatsapp_number(raw))


class ReminderFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.reception = User.objects.create_user("rec", password="x", role=User.Role.RECEPTION)
        cls.accountant = User.objects.create_user("acc", password="x", role=User.Role.ACCOUNTANT)
        cls.doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR, first_name="د. أحمد")
        cls.patient = Patient.objects.create(
            full_name="منى علي", national_id="29001011234599", birth_date=date(1990, 1, 1),
            gender="F", phone="01112223334",
        )
        tomorrow = timezone.localdate() + timedelta(days=1)
        cls.when = timezone.make_aware(datetime.combine(tomorrow, time(10, 30)))
        cls.visit = FollowUp.objects.create(patient=cls.patient, doctor=cls.doctor, scheduled_at=cls.when)

    def setUp(self):
        self.client.force_login(self.reception)

    def test_message_has_patient_time_and_file(self):
        text = reminder_message(self.visit)
        for part in ("منى علي", "10:30", self.patient.file_number, "د. أحمد", "تليفون العيادة: 01021615100"):
            self.assertIn(part, text)

    def test_reminders_page_lists_tomorrow(self):
        page = self.client.get(reverse("followups:reminders")).content.decode()
        self.assertIn("منى علي", page)
        self.assertIn("01112223334", page)
        # WhatsApp button present (the wa.me link is built when it is pressed, see next test)
        self.assertIn('name="channel" value="whatsapp"', page)

    def test_whatsapp_marks_sent_and_redirects(self):
        response = self.client.post(reverse("followups:reminder-send", args=[self.visit.pk]), {"channel": "whatsapp"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("https://wa.me/201112223334?text="))
        self.visit.refresh_from_db()
        self.assertTrue(self.visit.reminder_sent)
        self.assertEqual(self.visit.reminder_sent_by, self.reception)
        # Sent reminders drop out of the default "pending" view
        self.assertNotIn("منى علي", self.client.get(reverse("followups:reminders")).content.decode())

    def test_undo(self):
        url = reverse("followups:reminder-send", args=[self.visit.pk])
        self.client.post(url, {"channel": "manual"})
        self.client.post(url, {"channel": "undo"})
        self.visit.refresh_from_db()
        self.assertFalse(self.visit.reminder_sent)

    def test_reschedule_needs_new_reminder(self):
        self.client.post(reverse("followups:reminder-send", args=[self.visit.pk]), {"channel": "manual"})
        new_time = timezone.localtime(self.when + timedelta(hours=2))
        self.client.post(reverse("followups:update", args=[self.visit.pk]), {
            "patient": self.patient.pk, "doctor": self.doctor.pk,
            "scheduled_at": new_time.strftime("%Y-%m-%dT%H:%M"), "status": "SCHEDULED",
        })
        self.visit.refresh_from_db()
        self.assertEqual(self.visit.scheduled_at, new_time)
        self.assertFalse(self.visit.reminder_sent)

    def test_accountant_has_no_access(self):
        self.client.force_login(self.accountant)
        self.assertEqual(self.client.get(reverse("followups:reminders")).status_code, 403)
        response = self.client.post(reverse("followups:reminder-send", args=[self.visit.pk]), {"channel": "manual"})
        self.assertEqual(response.status_code, 403)


class ClosePastVisitsTests(TestCase):
    """Earlier days' visits still «في الانتظار» are flagged on today's page and closed in one click;
    today's waiting patients and past bookings (no-shows) are left alone."""

    def test_banner_and_close_all(self):
        reception = User.objects.create_user("rec", password="x", role=User.Role.RECEPTION)
        doctor = User.objects.create_user("doc", password="x", role=User.Role.DOCTOR)
        p = Patient.objects.create(full_name="مريض")
        old = timezone.now() - timedelta(days=3)
        stale = FollowUp.objects.create(patient=p, doctor=doctor, scheduled_at=old, status="CHECKED_IN")
        booked = FollowUp.objects.create(patient=p, doctor=doctor, scheduled_at=old - timedelta(hours=2), status="SCHEDULED")
        today = FollowUp.objects.create(patient=p, doctor=doctor, scheduled_at=timezone.now(), status="CHECKED_IN")
        self.client.force_login(reception)
        page = self.client.get(reverse("dashboard-home"))
        self.assertEqual(page.context["past_open_count"], 1)
        self.assertContains(page, "اقفلها كلها «تم الكشف»")
        self.client.post(reverse("followups:close-past"))
        for visit, status in ((stale, "COMPLETED"), (booked, "SCHEDULED"), (today, "CHECKED_IN")):
            visit.refresh_from_db()
            self.assertEqual(visit.status, status)
        self.assertNotContains(self.client.get(reverse("dashboard-home")), "اقفلها كلها")
