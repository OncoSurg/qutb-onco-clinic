from django.contrib import admin
from .models import ClinicalExam, Diagnosis, ExtraComplaintArea, HistoryPhrase, Patient, PatientAttachment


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


@admin.register(ExtraComplaintArea)
class ExtraComplaintAreaAdmin(admin.ModelAdmin):
    list_display = ("name", "is_active")
    list_editable = ("is_active",)
    search_fields = ("name",)


@admin.register(Diagnosis)
class DiagnosisAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "sort_order", "is_active")
    list_editable = ("category", "sort_order", "is_active")
    list_filter = ("category", "is_active")
    search_fields = ("name",)


@admin.register(ClinicalExam)
class ClinicalExamAdmin(admin.ModelAdmin):
    list_display = ("patient", "examined_at", "doctor", "diagnosis")
    search_fields = ("patient__full_name", "patient__file_number", "patient__phone")
    autocomplete_fields = ["patient"]
    list_select_related = ("patient", "doctor")


@admin.register(HistoryPhrase)
class HistoryPhraseAdmin(admin.ModelAdmin):
    """The history dropdowns: hide a wrong learned phrase, fix its spelling, or add one."""
    list_display = ("text", "field", "uses", "is_seed", "is_hidden")
    list_filter = ("field", "is_seed", "is_hidden")
    list_editable = ("is_hidden",)
    search_fields = ("text",)
