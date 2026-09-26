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
    phone = models.CharField(max_length=20, blank=True)
    specialty = models.CharField(max_length=120, blank=True, verbose_name="التخصص")

    def is_admin(self):
        return self.role == self.Role.ADMIN

    def is_doctor(self):
        return self.role == self.Role.DOCTOR

    def can(self, capability):
        from .permissions import has_capability
        return has_capability(self, capability)

    def __str__(self):
        return f"{self.get_full_name() or self.username} ({self.get_role_display()})"
