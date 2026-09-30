from django.urls import path
from . import views

app_name = "billing"

urlpatterns = [
    path("", views.invoice_list, name="list"),
    path("new/", views.invoice_create, name="create"),
    path("reports/", views.financial_report, name="report"),
    path("reports/excel/", views.financial_report_excel, name="report-excel"),
    path("expenses/", views.expense_list, name="expenses"),
    path("expenses/new/", views.expense_edit, name="expense-create"),
    path("expenses/<int:pk>/edit/", views.expense_edit, name="expense-update"),
    path("expenses/<int:pk>/delete/", views.expense_delete, name="expense-delete"),
    path("payees/", views.payees, name="payees"),
    path("payees/pay/", views.payout_create, name="payout-create"),
    path("payees/payouts/<int:pk>/delete/", views.payout_delete, name="payout-delete"),
    path("<int:pk>/", views.invoice_detail, name="detail"),
    path("<int:pk>/edit/", views.invoice_update, name="update"),
    path("<int:pk>/payments/", views.payment_add, name="payment-add"),
    path("visits/<int:pk>/charge/", views.visit_charge, name="visit-charge"),
]
