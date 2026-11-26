from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """
    نموذج المستخدم المخصص - يضيف نظام الأدوار (الصلاحيات) فوق نظام المصادقة
    المدمج في Django (والذي يوفر تشفير كلمات المرور وتسجيل الدخول الآمن جاهزًا).
    """

    class Role(models.TextChoices):
        ADMIN = "ADMIN", "مدير النظام"
        DOCTOR = "DOCTOR", "طبيب"
        RECEPTION = "RECEPTION", "ممرض / موظف استقبال"
        ACCOUNTANT = "ACCOUNTANT", "محاسب"

    role = models.CharField(max_length=20, choices=Role.choices, default=Role.RECEPTION)
    # the user's own screen language («EN / ع» in the top bar); Arabic by default (2026-11-26)
    language = models.CharField(max_length=2, choices=[("ar", "العربية"), ("en", "English")], default="ar",
                                verbose_name="لغة البرنامج")
    phone = models.CharField(max_length=20, blank=True)
    specialty = models.CharField(max_length=120, blank=True, verbose_name="التخصص")
    # Set when someone else chose this user's password (new account, reset by the admin):
    # the user must pick their own before using the system (see accounts.middleware)
    must_change_password = models.BooleanField(
        default=False, verbose_name="يجب تغيير كلمة المرور عند الدخول",
        help_text="علّمها عند إعطاء المستخدم كلمة مرور مؤقتة",
    )

    def is_admin(self):
        return self.role == self.Role.ADMIN

    def is_doctor(self):
        return self.role == self.Role.DOCTOR

    def can(self, capability):
        from .permissions import has_capability
        return has_capability(self, capability)

    def __str__(self):
        from oncoclinic_core.i18n import tr
        return f"{self.get_full_name() or self.username} ({tr(self.get_role_display())})"
