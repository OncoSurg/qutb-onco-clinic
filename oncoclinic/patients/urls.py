from django.urls import path
from . import views

app_name = "patients"

urlpatterns = [
    path("", views.patient_list, name="list"),
    path("new/", views.patient_create, name="create"),
    path("<int:pk>/", views.patient_detail, name="detail"),
    path("<int:pk>/edit/", views.patient_update, name="update"),
    path("<int:pk>/visit/", views.patient_visit, name="visit"),
    path("<int:pk>/merge/", views.merge, name="merge"),
    path("duplicates/", views.duplicates, name="duplicates"),
    path("lists/", views.lists, name="lists"),
    path("lists/phrase/", views.phrase_add, name="phrase-add"),
    path("lists/template/", views.template_add, name="template-add"),
    path("<int:pk>/attachments/", views.attachment_upload, name="attachment-upload"),
    path("<int:pk>/exam/", views.exam_save, name="exam-save"),
]
