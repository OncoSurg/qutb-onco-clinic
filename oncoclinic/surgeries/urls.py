from django.urls import path
from . import views

app_name = "surgeries"

urlpatterns = [
    path("", views.surgery_list, name="list"),
    path("new/", views.surgery_create, name="create"),
    path("import/", views.import_upload, name="import"),
    path("import/review/", views.import_review, name="import-review"),
    path("<int:pk>/", views.surgery_detail, name="detail"),
    path("<int:pk>/edit/", views.surgery_update, name="update"),
    path("<int:pk>/consent/", views.consent, name="consent"),
    path("<int:pk>/attachments/", views.attachment_upload, name="attachment-upload"),
    path("<int:pk>/pathology/", views.pathology_upload, name="pathology-upload"),
]
