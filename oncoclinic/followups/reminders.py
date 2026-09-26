"""Appointment reminders: Egyptian phone normalization, message text, WhatsApp link.

Sending is done by staff (WhatsApp click-to-chat or copy/paste SMS); no paid gateway yet.
An automatic gateway can later reuse reminder_message() and whatsapp_number().
"""
import re
from urllib.parse import quote

from django.conf import settings
from django.utils import dateformat, timezone

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
EGYPT_MOBILE = re.compile(r"^201[0125]\d{8}$")


def whatsapp_number(phone):
    """'010 1234 5678' / '+20 10...' / '٠١٠...' -> '201012345678'; None if not an Egyptian mobile."""
    digits = re.sub(r"\D", "", (phone or "").translate(ARABIC_DIGITS))
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith("01") and len(digits) == 11:
        digits = "2" + digits
    elif digits.startswith("1") and len(digits) == 10:
        digits = "20" + digits
    return digits if EGYPT_MOBILE.match(digits) else None


def reminder_message(followup):
    local = timezone.localtime(followup.scheduled_at)
    visit = "متابعة بعد العملية" if followup.related_surgery_id else "المتابعة"
    doctor = ""
    if followup.doctor:
        doctor = f" مع {followup.doctor.get_full_name() or followup.doctor.username}"
    lines = [
        f"السلام عليكم أ/ {followup.patient.full_name}،",
        f"نذكّر حضرتك بموعد {visit} في {settings.CLINIC_NAME} "
        f"يوم {dateformat.format(local, 'l j F')} الساعة {dateformat.format(local, 'g:i A')}{doctor}.",
        "برجاء الرد بكلمة «تأكيد»، أو التواصل معنا إذا أردت تغيير الموعد.",
    ]
    if settings.CLINIC_PHONE:
        lines.append(f"تليفون العيادة: {settings.CLINIC_PHONE}")
    lines.append(f"رقم الملف: {followup.patient.file_number}")
    return "\n".join(lines)


def whatsapp_url(followup, message=None):
    number = whatsapp_number(followup.patient.phone)
    if not number:
        return None
    return f"https://wa.me/{number}?text={quote(message or reminder_message(followup))}"
