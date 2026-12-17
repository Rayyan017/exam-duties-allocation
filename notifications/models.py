from django.conf import settings
from django.db import models


class Notification(models.Model):
    """A message for one staff member, saved so it survives page refreshes."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='notifications',
    )
    message = models.TextField()
    roster = models.ForeignKey(
        'allocation.Roster', null=True, blank=True,
        on_delete=models.SET_NULL, related_name='notifications',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    is_read = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at', '-id']

    def __str__(self):
        return f'{self.user.username}: {self.message[:40]}'