from django.contrib import admin

from .models import Drug, ExamTemplate, Prescription, PrescriptionItem, TumorBoardDecision


@admin.register(Drug)
class DrugAdmin(admin.ModelAdmin):
    list_display = ("trade_name", "strength", "form", "generic_name", "default_dose", "default_duration", "is_active")
    list_editable = ("default_dose", "default_duration", "is_active")
    list_filter = ("is_active", "form")
    search_fields = ("trade_name", "generic_name")


@admin.register(ExamTemplate)
class ExamTemplateAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "sort_order", "is_active")
    list_editable = ("sort_order", "is_active")


class PrescriptionItemInline(admin.TabularInline):
    model = PrescriptionItem
    extra = 0


@admin.register(Prescription)
class PrescriptionAdmin(admin.ModelAdmin):
    list_display = ("patient", "created_at", "doctor", "diagnosis")
    search_fields = ("patient__full_name", "patient__file_number", "patient__phone")
    inlines = [PrescriptionItemInline]
    autocomplete_fields = ["patient"]
    list_select_related = ("patient", "doctor")


@admin.register(TumorBoardDecision)
class TumorBoardDecisionAdmin(admin.ModelAdmin):
    list_display = ("patient", "meeting_date", "plan", "recorded_by")
    list_filter = ("plan",)
    search_fields = ("patient__full_name", "patient__file_number")
    autocomplete_fields = ["patient"]
