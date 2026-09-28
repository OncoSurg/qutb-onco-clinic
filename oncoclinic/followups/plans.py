"""Post-operative follow-up plans: turn a protocol into dated appointments after a surgery.

Offsets are months after the surgery date. Fridays (clinic closed) move to the Saturday after.
"""
from calendar import monthrange
from datetime import date, datetime, time, timedelta

from django.utils import timezone

PROTOCOLS = {
    "3m2y_6m5y": ("كل 3 شهور لمدة سنتين، ثم كل 6 شهور حتى 5 سنوات",
                  [3, 6, 9, 12, 15, 18, 21, 24, 30, 36, 42, 48, 54, 60]),
    "3m1y": ("كل 3 شهور لمدة سنة", [3, 6, 9, 12]),
    "6m5y": ("كل 6 شهور لمدة 5 سنوات", [6, 12, 18, 24, 30, 36, 42, 48, 54, 60]),
    "12m5y": ("سنويًا لمدة 5 سنوات", [12, 24, 36, 48, 60]),
    "custom": ("مخصّص: كل عدد شهور تحدده", None),
}

DEFAULT_TESTS = ("صورة دم كاملة، وظائف كبد وكلى، دلالات الأورام المناسبة للحالة، "
                 "وأشعة المتابعة حسب البروتوكول (موجات صوتية / أشعة مقطعية / ماموجرام).")
WOUND_CHECK_DAYS = 10
FRIDAY = 4


def add_months(day, months):
    month0 = day.month - 1 + months
    year, month = day.year + month0 // 12, month0 % 12 + 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def skip_friday(day):
    return day + timedelta(days=1) if day.weekday() == FRIDAY else day


def plan_dates(surgery_day, protocol, every=None, count=None, wound_check=False):
    """[(date, label)] in order. Custom: `every` months, `count` visits."""
    offsets = PROTOCOLS[protocol][1] if protocol != "custom" else [every * i for i in range(1, count + 1)]
    visits = []
    if wound_check:
        visits.append((skip_friday(surgery_day + timedelta(days=WOUND_CHECK_DAYS)), "متابعة الجرح"))
    for months in offsets:
        visits.append((skip_friday(add_months(surgery_day, months)), f"متابعة بعد {period_label(months)}"))
    return visits


def period_label(months):
    """3 -> "3 شهور", 15 -> "15 شهرًا", 12 -> "سنة", 24 -> "سنتين", 36 -> "3 سنوات"."""
    if months % 12 == 0:
        years = months // 12
        return {1: "سنة", 2: "سنتين"}.get(years, f"{years} سنوات" if years <= 10 else f"{years} سنة")
    return f"{months} شهور" if months <= 10 else f"{months} شهرًا"


def aware(day, at):
    return timezone.make_aware(datetime.combine(day, at))


__all__ = ["PROTOCOLS", "DEFAULT_TESTS", "plan_dates", "aware", "time"]
