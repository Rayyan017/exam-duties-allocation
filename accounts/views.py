from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render

from allocation.services import current_roster, duties_for_user, roster_totals
from exams.models import ExamSession, Room
from notifications.models import Notification
from staff.models import Staff

from .models import UserProfile
from .permissions import coordinator_required, get_role, staff_required


@login_required
def dashboard_redirect(request):
    """Send each logged-in user to the dashboard for their role."""
    role = get_role(request.user)
    if role == UserProfile.COORDINATOR:
        return redirect('accounts:coordinator_dashboard')
    if role == UserProfile.STAFF:
        return redirect('accounts:staff_dashboard')
    raise PermissionDenied


@coordinator_required
def coordinator_dashboard(request):
    allocated, unfilled = roster_totals(current_roster())
    context = {
        'total_staff': Staff.objects.count(),
        'total_exams': ExamSession.objects.count(),
        'total_rooms': Room.objects.count(),
        'allocated': allocated,
        'unfilled': unfilled,
    }
    return render(request, 'accounts/coordinator_dashboard.html', context)


@staff_required
def staff_dashboard(request):
    # Only this user's own duties (latest PUBLISHED roster) and own notifications.
    roster, duties, total_hours = duties_for_user(request.user)
    own = Notification.objects.filter(user=request.user)
    return render(request, 'accounts/staff_dashboard.html', {
        'roster': roster,
        'duties': duties,
        'total_hours': total_hours,
        'notifications': list(own[:10]),
        'unread_count': own.filter(is_read=False).count(),
    })