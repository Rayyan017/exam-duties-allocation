from django.urls import path

from . import views

app_name = 'exams'

urlpatterns = [
    path('rooms/', views.room_list, name='room_list'),
    path('rooms/<int:pk>/edit/', views.room_edit, name='room_edit'),
    path('rooms/<int:pk>/delete/', views.room_delete, name='room_delete'),
    path('', views.exam_list, name='exam_list'),
    path('add/', views.exam_create, name='exam_create'),
    path('<int:pk>/', views.exam_detail, name='exam_detail'),
    path('<int:pk>/edit/', views.exam_edit, name='exam_edit'),
    path('<int:pk>/delete/', views.exam_delete, name='exam_delete'),
    path('requirements/<int:pk>/edit/', views.requirement_edit, name='requirement_edit'),
    path('requirements/<int:pk>/delete/', views.requirement_delete, name='requirement_delete'),
]