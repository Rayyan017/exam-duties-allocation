from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q


class Staff(models.Model):
    """A teacher or staff member who can be assigned invigilation duties."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='staff_member',
    )
    full_name = models.CharField(max_length=100)
    department = models.CharField(max_length=100)
    max_duties = models.PositiveSmallIntegerField(
        default=5,
        help_text='Maximum total duties in the examination period (0 = never assign).',
    )
    max_duties_per_day = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text='Optional. Maximum duties on a single day. Leave blank for no daily limit.',
    )
    is_active = models.BooleanField(
        default=True,
        help_text='Inactive staff are never assigned new duties.',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['full_name']
        verbose_name_plural = 'staff'
        constraints = [
            models.CheckConstraint(
                condition=Q(max_duties_per_day__isnull=True) | Q(max_duties_per_day__gte=1),
                name='staff_per_day_limit_positive',
            ),
        ]

    def __str__(self):
        return self.full_name


class Availability(models.Model):
    """A period when a staff member is NOT available for duty."""

    staff = models.ForeignKey(
        Staff,
        on_delete=models.CASCADE,
        related_name='unavailability',
    )
    date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['date', 'start_time']
        verbose_name_plural = 'availability'
        constraints = [
            models.CheckConstraint(
                condition=Q(end_time__gt=F('start_time')),
                name='availability_end_after_start',
            ),
        ]

    def clean(self):
        # Friendly message for forms; the database constraint is the safety net.
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValidationError('End time must be later than start time.')

    def __str__(self):
        return f'{self.staff} unavailable {self.date} {self.start_time:%H:%M}-{self.end_time:%H:%M}'