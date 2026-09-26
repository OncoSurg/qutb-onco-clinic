from django.contrib import admin
from .models import Patient, PatientAttachment


class PatientAttachmentInline(admin.TabularInline):
    model = PatientAttachment
    extra = 1


@admin.register(Patient)
class PatientAdmin(admin.ModelAdmin):
    list_display = ("file_number", "full_name", "phone", "tumor_type", "treating_oncologist", "current_status", "created_at")
    list_filter = ("current_status", "gender")
    search_fields = ("full_name", "national_id", "phone", "file_number", "treating_oncologist")
    inlines = [PatientAttachmentInline]
    readonly_fields = ("file_number",)
