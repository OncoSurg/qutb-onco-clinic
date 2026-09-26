from django.contrib import admin
from .models import FollowUp


@admin.register(FollowUp)
class FollowUpAdmin(admin.ModelAdmin):
    list_display = ("patient", "doctor", "scheduled_at", "status", "patient_trend")
    list_filter = ("status", "patient_trend")
    search_fields = ("patient__full_name", "patient__file_number")
    autocomplete_fields = ["patient"]
