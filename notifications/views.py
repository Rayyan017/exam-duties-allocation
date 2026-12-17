from django.shortcuts import redirect
from django.views.decorators.http import require_POST

from accounts.permissions import staff_required

from .models import Notification


@staff_required
@require_POST
def mark_all_read(request):
    # Only the logged-in user's own notifications.
    Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
    return redirect('accounts:staff_dashboard')