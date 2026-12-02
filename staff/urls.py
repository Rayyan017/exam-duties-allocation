from django.urls import path

from . import views

app_name = 'staff'

urlpatterns = [
    path('', views.staff_list, name='list'),
    path('add/', views.staff_create, name='create'),
    path('<int:pk>/', views.staff_detail, name='detail'),
    path('<int:pk>/edit/', views.staff_edit, name='edit'),
    path('<int:pk>/toggle-active/', views.staff_toggle_active, name='toggle_active'),
    path('availability/<int:pk>/delete/', views.availability_delete, name='availability_delete'),
]