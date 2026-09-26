from django.urls import path
from . import views

app_name = "billing"

urlpatterns = [
    path("", views.invoice_list, name="list"),
    path("new/", views.invoice_create, name="create"),
    path("reports/", views.financial_report, name="report"),
    path("reports/excel/", views.financial_report_excel, name="report-excel"),
    path("<int:pk>/", views.invoice_detail, name="detail"),
    path("<int:pk>/edit/", views.invoice_update, name="update"),
    path("<int:pk>/payments/", views.payment_add, name="payment-add"),
]
