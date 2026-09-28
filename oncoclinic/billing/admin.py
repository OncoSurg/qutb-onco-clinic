from django.contrib import admin
from .models import ConsultationPrice, Expense, Invoice, InvoiceItem, Payment, Payout


class InvoiceItemInline(admin.TabularInline):
    model = InvoiceItem
    extra = 1


class PaymentInline(admin.TabularInline):
    model = Payment
    extra = 0


@admin.register(ConsultationPrice)
class ConsultationPriceAdmin(admin.ModelAdmin):
    list_display = ("consultation_type", "price")


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ("invoice_number", "patient_name", "file_number", "phone",
                    "total_amount", "amount_paid", "remaining_amount", "payment_status")
    list_filter = ("payment_status", "payment_method")
    search_fields = ("invoice_number", "patient__full_name", "patient__file_number", "patient__phone")
    list_select_related = ("patient",)

    @admin.display(description="المريض", ordering="patient__full_name")
    def patient_name(self, obj):
        return obj.patient.full_name

    @admin.display(description="رقم الملف", ordering="patient__file_number")
    def file_number(self, obj):
        return obj.patient.file_number

    @admin.display(description="التليفون")
    def phone(self, obj):
        return obj.patient.phone
    inlines = [InvoiceItemInline, PaymentInline]
    # Paid amount and status are derived from the Payment rows
    readonly_fields = ("invoice_number", "amount_paid", "payment_status")
    autocomplete_fields = ["patient"]

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        form.instance.refresh_payment_totals()


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ("date", "category", "description", "amount", "method", "paid_to", "recorded_by")
    list_filter = ("category", "method")
    search_fields = ("description", "paid_to")
    date_hierarchy = "date"


@admin.register(Payout)
class PayoutAdmin(admin.ModelAdmin):
    list_display = ("date", "payee", "item_type", "amount", "method", "recorded_by")
    list_filter = ("item_type", "method")
    search_fields = ("payee", "notes")
    date_hierarchy = "date"
