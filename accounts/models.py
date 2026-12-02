from django.conf import settings
from django.db import models


class UserProfile(models.Model):
    """Stores the role of each login account (one profile per user)."""

    COORDINATOR = 'coordinator'
    STAFF = 'staff'
    ROLE_CHOICES = [
        (COORDINATOR, 'Examination Coordinator'),
        (STAFF, 'Staff Member / Invigilator'),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='profile',
    )
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=STAFF)

    def __str__(self):
        return f'{self.user.username} ({self.get_role_display()})'