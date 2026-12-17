from django.contrib import admin
from django.urls import include, path

from accounts.views import dashboard_redirect

urlpatterns = [
    path('admin/', admin.site.urls),
    path('accounts/', include('accounts.urls')),
    path('staff/', include('staff.urls')),
    path('exams/', include('exams.urls')),
    path('allocation/', include('allocation.urls')),
    path('notifications/', include('notifications.urls')),
    # Home sends each user to the dashboard for their role.
    path('', dashboard_redirect, name='home'),
]