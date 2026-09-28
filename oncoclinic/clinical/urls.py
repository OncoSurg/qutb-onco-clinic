from django.urls import path

from . import views

app_name = "clinical"

urlpatterns = [
    path("patients/<int:patient_pk>/prescriptions/new/", views.prescription_create, name="prescription-create"),
    path("prescriptions/<int:pk>/", views.prescription_print, name="prescription-print"),
    path("patients/<int:patient_pk>/tumor-board/", views.tumor_board_add, name="tumor-board-add"),
]
