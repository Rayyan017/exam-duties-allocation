from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path

from . import views
from .forms import BootstrapAuthenticationForm

app_name = 'accounts'

urlpatterns = [
    path(
        'login/',
        LoginView.as_view(
            template_name='accounts/login.html',
            authentication_form=BootstrapAuthenticationForm,
            redirect_authenticated_user=True,
        ),
        name='login',
    ),
    path('logout/', LogoutView.as_view(), name='logout'),  # POST only
    path('coordinator/', views.coordinator_dashboard, name='coordinator_dashboard'),
    path('staff-portal/', views.staff_dashboard, name='staff_dashboard'),
]