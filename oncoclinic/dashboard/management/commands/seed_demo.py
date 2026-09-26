"""Development-only demo data: test users plus fictional patients, visits and surgeries.

Usage: python manage.py seed_demo
Refuses to run when DEBUG is False. Safe to re-run (skips existing records).
"""
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from accounts.models import User
from billing.models import ConsultationPrice
from followups.models import FollowUp
from patients.models import Patient
from surgeries.models import Surgery, SurgeryType

# Test accounts for local development only. Never use these on a real server.
DEMO_PASSWORD = "qutb-demo-2026"
DEMO_USERS = [
    ("admin", "مدير", "النظام", User.Role.ADMIN, True),
    ("dr_demo", "د. أحمد", "سالم", User.Role.DOCTOR, False),
    ("dr_demo2", "د. مروان", "عادل", User.Role.DOCTOR, False),
    ("reception", "منى", "حسن", User.Role.RECEPTION, False),
    ("accountant", "خالد", "فؤاد", User.Role.ACCOUNTANT, False),
]

PATIENTS = [
    # name, national_id, birth, gender, phone, tumor, stage, location, status, oncologist, center, chemo, rt
    ("فاطمة محمود عبد الله", "27201011234567", date(1972, 1, 1), "F", "01000000001",
     "سرطان الثدي الأيسر - Invasive ductal carcinoma", "IIA", "الثدي الأيسر", "STABLE",
     "د. هاني فاروق", "مركز الأورام - بني سويف",
     "AC × 4 جرعات ثم Paclitaxel أسبوعي × 12 (مارس – أغسطس 2026). استجابة جيدة.", ""),
    ("محمد عبد الرحمن علي", "26105051234568", date(1961, 5, 5), "M", "01000000002",
     "سرطان القولون السيني", "III · T3N1M0", "القولون السيني", "IMPROVING",
     "د. سارة القاضي", "مستشفى جامعة بني سويف",
     "FOLFOX مساعد × 6 من 12 جرعة حتى الآن.", ""),
    ("زينب خالد إبراهيم", "28806211234569", date(1988, 6, 21), "F", "01000000003",
     "كتلة بالغدة الدرقية - Bethesda V", "", "الفص الأيمن للغدة الدرقية", "UNDER_EVALUATION",
     "", "", "", ""),
    ("حسن السيد مصطفى", "25501301234560", date(1955, 1, 30), "M", "01000000004",
     "سرطان المعدة", "IIIB", "غار المعدة", "DETERIORATING",
     "د. هاني فاروق", "مركز الأورام - بني سويف",
     "FLOT قبل الجراحة × 4 دورات.", "علاج إشعاعي تلطيفي 30 Gy / 10# (يوليو 2026)."),
    ("سعاد أحمد يوسف", "26809091234561", date(1968, 9, 9), "F", "01000000005",
     "سرطان المستقيم", "II", "المستقيم - 8 سم من الشرج", "STABLE",
     "د. سارة القاضي", "مستشفى جامعة بني سويف",
     "Capecitabine مصاحب للإشعاع.", "50.4 Gy / 28# على الحوض (أبريل – مايو 2026)."),
]


class Command(BaseCommand):
    help = "Create demo users and fictional patient data for local development (DEBUG only)."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("seed_demo runs only with DEBUG=True.")

        users = {}
        for username, first, last, role, superuser in DEMO_USERS:
            user = User.objects.filter(username=username).first()
            if not user:
                user = User(username=username, first_name=first, last_name=last, role=role,
                            is_staff=superuser, is_superuser=superuser)
                user.set_password(DEMO_PASSWORD)
                user.save()
                self.stdout.write(f"user: {username}")
            users.setdefault(role, user)
        doctor = users[User.Role.DOCTOR]

        patients = []
        for (name, nid, birth, gender, phone, tumor, stage, loc, status,
             onc, center, chemo, rt) in PATIENTS:
            p, created = Patient.objects.get_or_create(national_id=nid, defaults=dict(
                full_name=name, birth_date=birth, gender=gender, phone=phone,
                tumor_type=tumor, tumor_stage=stage, tumor_location=loc, current_status=status,
                treating_oncologist=onc, treating_center=center,
                chemotherapy_given=chemo, radiotherapy_given=rt,
                registered_by=users[User.Role.RECEPTION],
            ))
            patients.append(p)
            if created:
                self.stdout.write(f"patient: {p}")

        for kind, price in ((ConsultationPrice.ConsultationType.INITIAL, 500),
                            (ConsultationPrice.ConsultationType.FOLLOWUP, 300),
                            (ConsultationPrice.ConsultationType.EMERGENCY, 700)):
            ConsultationPrice.objects.get_or_create(consultation_type=kind, defaults={"price": Decimal(price)})

        mastectomy, _ = SurgeryType.objects.get_or_create(
            name="استئصال الثدي الجذري المعدل", defaults={"default_price": Decimal("25000")})
        colectomy, _ = SurgeryType.objects.get_or_create(
            name="استئصال القولون بالمنظار", defaults={"default_price": Decimal("40000")})

        tz = timezone.get_current_timezone()
        at = lambda d, h, m=0: timezone.make_aware(datetime.combine(d, time(h, m)), tz)
        today = timezone.localdate()

        if not Surgery.objects.exists():
            Surgery.objects.create(patient=patients[0], surgery_type=mastectomy, date=at(today - timedelta(days=150), 10),
                                   lead_surgeon=doctor, anesthesia_type="GENERAL", duration_minutes=150,
                                   outcome=Surgery.Outcome.SUCCESS)
            Surgery.objects.create(patient=patients[1], surgery_type=colectomy, date=at(today + timedelta(days=3), 9),
                                   lead_surgeon=doctor, anesthesia_type="GENERAL", duration_minutes=210,
                                   anesthesiologist="د. سامي نبيل")

        if not FollowUp.objects.exists():
            now = timezone.now()
            visits = [
                (patients[0], at(today, 9), FollowUp.VisitStatus.COMPLETED, None),
                (patients[1], at(today, 9, 30), FollowUp.VisitStatus.IN_CONSULTATION, None),
                (patients[2], at(today, 10), FollowUp.VisitStatus.CHECKED_IN, now - timedelta(minutes=25)),
                (patients[3], at(today, 10, 30), FollowUp.VisitStatus.CHECKED_IN, now - timedelta(minutes=8)),
                (patients[4], at(today, 11), FollowUp.VisitStatus.SCHEDULED, None),
                (patients[0], at(today + timedelta(days=2), 12), FollowUp.VisitStatus.SCHEDULED, None),
                (patients[2], at(today + timedelta(days=4), 10), FollowUp.VisitStatus.SCHEDULED, None),
            ]
            for patient, when, status, checked_in in visits:
                FollowUp.objects.create(patient=patient, doctor=doctor, scheduled_at=when,
                                        status=status, checked_in_at=checked_in)
            self.stdout.write(f"visits: {len(visits)}")

        self.stdout.write(self.style.SUCCESS(
            f"Done. Demo users: {', '.join(u[0] for u in DEMO_USERS)} (password in seed_demo.py)."
        ))
