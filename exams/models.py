import datetime

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q


class Room(models.Model):
    """An examination room."""

    name = models.CharField(max_length=50, unique=True)
    capacity = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])

    class Meta:
        ordering = ['name']
        constraints = [
            models.CheckConstraint(
                condition=Q(capacity__gte=1),
                name='room_capacity_positive',
            ),
        ]

    def __str__(self):
        return self.name


class ExamSession(models.Model):
    """An existing examination in the timetable (the system never creates the timetable)."""

    course_name = models.CharField(max_length=150)
    exam_date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    details = models.TextField(blank=True, help_text='Optional notes about the examination.')

    class Meta:
        ordering = ['exam_date', 'start_time', 'end_time', 'course_name']
        constraints = [
            models.CheckConstraint(
                condition=Q(end_time__gt=F('start_time')),
                name='exam_end_after_start',
            ),
        ]

    def clean(self):
        # Friendly message for forms; the database constraint is the safety net.
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValidationError({'end_time': 'End time must be later than start time.'})

    @property
    def duration_minutes(self):
        start = datetime.datetime.combine(self.exam_date, self.start_time)
        end = datetime.datetime.combine(self.exam_date, self.end_time)
        return int((end - start).total_seconds() // 60)

    @property
    def duration_hours(self):
        return self.duration_minutes / 60

    def __str__(self):
        return f'{self.course_name} ({self.exam_date})'


class ExamRoomRequirement(models.Model):
    """How many invigilators one room needs for one examination."""

    session = models.ForeignKey(
        ExamSession,
        on_delete=models.CASCADE,
        related_name='requirements',
    )
    room = models.ForeignKey(
        Room,
        on_delete=models.PROTECT,  # a room in use cannot be deleted
        related_name='requirements',
    )
    required_invigilators = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)],
    )

    class Meta:
        ordering = ['room__name']
        constraints = [
            models.UniqueConstraint(
                fields=['session', 'room'],
                name='unique_room_per_exam',
            ),
            models.CheckConstraint(
                condition=Q(required_invigilators__gte=1),
                name='requirement_at_least_one',
            ),
        ]

    def __str__(self):
        return f'{self.session.course_name} / {self.room.name} ({self.required_invigilators})'