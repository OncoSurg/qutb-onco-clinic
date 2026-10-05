from django.contrib import admin
from .models import FollowUp


@admin.register(FollowUp)
class FollowUpAdmin(admin.ModelAdmin):
    list_display = ("patient_name", "file_number", "phone", "doctor", "scheduled_at", "visit_type", "status")
    list_filter = ("status", "visit_type")
    search_fields = ("patient__full_name", "patient__file_number", "patient__phone")
    list_select_related = ("patient", "doctor")

    @admin.display(description="المريض", ordering="patient__full_name")
    def patient_name(self, obj):
        return obj.patient.full_name

    @admin.display(description="رقم الملف", ordering="patient__file_number")
    def file_number(self, obj):
        return obj.patient.file_number

    @admin.display(description="التليفون")
    def phone(self, obj):
        return obj.patient.phone
    autocomplete_fields = ["patient"]
