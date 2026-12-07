from django.urls import path

from . import views

app_name = 'allocation'

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('generate/', views.generate, name='generate'),
    path('discard/', views.discard, name='discard'),
    path('rosters/', views.roster_list, name='roster_list'),
    path('rosters/<int:pk>/', views.roster_detail, name='roster_detail'),
    path('rosters/<int:pk>/publish/', views.roster_publish, name='roster_publish'),
    path('rosters/<int:pk>/export/', views.roster_export, name='roster_export'),
    path('rosters/<int:pk>/print/', views.roster_print, name='roster_print'),
    path('revise/', views.revise, name='revise'),
    path('duties/<int:pk>/replace/', views.replace, name='replace'),
    path('vacancies/<int:pk>/fill/', views.fill, name='fill_vacancy'),
]