from django.urls import path
from . import views

app_name = "followups"

urlpatterns = [
    path("", views.schedule, name="schedule"),
    path("new/", views.followup_create, name="create"),
    path("<int:pk>/edit/", views.followup_update, name="update"),
    path("<int:pk>/status/", views.set_status, name="set-status"),
    path("close-past/", views.close_past_visits, name="close-past"),
    path("reminders/", views.reminders, name="reminders"),
    path("plan/<int:surgery_pk>/", views.plan, name="plan"),
    path("<int:pk>/reminder/", views.reminder_send, name="reminder-send"),
]
