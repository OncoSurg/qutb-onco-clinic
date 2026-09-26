from django.contrib import admin
from .models import ConsultationPrice, Invoice, InvoiceItem, Payment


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
    list_display = ("invoice_number", "patient", "total_amount", "amount_paid", "remaining_amount", "payment_status")
    list_filter = ("payment_status", "payment_method")
    search_fields = ("invoice_number", "patient__full_name")
    inlines = [InvoiceItemInline, PaymentInline]
    # Paid amount and status are derived from the Payment rows
    readonly_fields = ("invoice_number", "amount_paid", "payment_status")
    autocomplete_fields = ["patient"]

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        form.instance.refresh_payment_totals()
