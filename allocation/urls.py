from django.urls import path

from . import views

app_name = 'allocation'

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('generate/', views.generate, name='generate'),
    path('discard/', views.discard, name='discard'),
]