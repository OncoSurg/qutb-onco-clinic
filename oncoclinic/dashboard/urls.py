from django.urls import path
from . import views

urlpatterns = [
    path('', views.home, name='dashboard-home'),
    path('statistics/', views.statistics, name='statistics'),
    path('statistics/excel/', views.statistics_excel, name='statistics-excel'),
]
