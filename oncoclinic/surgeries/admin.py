from django.contrib import admin
from .models import SurgeryType, Surgery, SurgeryAttachment


class SurgeryAttachmentInline(admin.TabularInline):
    model = SurgeryAttachment
    extra = 1


@admin.register(SurgeryType)
class SurgeryTypeAdmin(admin.ModelAdmin):
    list_display = ("name", "default_price", "is_active")
    list_filter = ("is_active",)


@admin.register(Surgery)
class SurgeryAdmin(admin.ModelAdmin):
    list_display = ("patient_name", "file_number", "phone", "surgery_type", "date", "lead_surgeon", "outcome")
    list_filter = ("outcome", "anesthesia_type", "service_type", "pathology_sent")
    search_fields = ("patient__full_name", "patient__file_number", "patient__phone")
    list_select_related = ("patient", "surgery_type", "lead_surgeon")

    @admin.display(description="المريض", ordering="patient__full_name")
    def patient_name(self, obj):
        return obj.patient.full_name

    @admin.display(description="رقم الملف", ordering="patient__file_number")
    def file_number(self, obj):
        return obj.patient.file_number

    @admin.display(description="التليفون")
    def phone(self, obj):
        return obj.patient.phone
    inlines = [SurgeryAttachmentInline]
    autocomplete_fields = ["patient"]
    raw_id_fields = ["pathology_files"]  # a patient attachment id; never list every file of every patient


admin.site.site_header = "عيادة قطب للأورام - لوحة الإدارة"
admin.site.site_title = "عيادة قطب للأورام"
