from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied

from .models import UserProfile


def get_role(user):
    """Return the user's role, or None if anonymous or without a profile."""
    if not user.is_authenticated:
        return None
    # Query fresh each time so a role change takes effect immediately.
    profile = UserProfile.objects.filter(user=user).first()
    return profile.role if profile else None


def role_required(role):
    """Decorator factory: only users with `role` may run the view.

    - Not logged in  -> redirect to the login page.
    - Wrong role     -> 403 Forbidden (PermissionDenied).
    """
    def decorator(view_func):
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if get_role(request.user) != role:
                raise PermissionDenied
            return view_func(request, *args, **kwargs)
        return wrapper
    return decorator


coordinator_required = role_required(UserProfile.COORDINATOR)
staff_required = role_required(UserProfile.STAFF)