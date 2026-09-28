from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import User


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    list_display = ("username", "get_full_name", "role", "phone", "is_active", "must_change_password")
    list_filter = ("role", "is_active", "must_change_password")
    fieldsets = UserAdmin.fieldsets + (
        ("بيانات إضافية", {"fields": ("role", "phone", "specialty", "must_change_password")}),
    )
    add_fieldsets = UserAdmin.add_fieldsets + (
        ("بيانات إضافية", {"fields": ("first_name", "last_name", "role", "specialty")}),
    )

    def save_model(self, request, obj, form, change):
        if not change:
            # The admin chose this password: the new user must replace it on first login
            obj.must_change_password = True
        super().save_model(request, obj, form, change)

    def user_change_password(self, request, id, form_url=""):
        response = super().user_change_password(request, id, form_url)
        # A password set by the admin for someone else is temporary
        if request.method == "POST" and response.status_code == 302 and str(request.user.pk) != str(id):
            User.objects.filter(pk=id).update(must_change_password=True)
        return response
