from django.contrib import admin
from django.urls import path
from django.views.generic import TemplateView

urlpatterns = [
    path('admin/', admin.site.urls),
    # Temporary landing page; replaced by role-based dashboards in Phase 2.
    path('', TemplateView.as_view(template_name='home.html'), name='home'),
]