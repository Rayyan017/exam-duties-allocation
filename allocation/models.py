from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q

from exams.models import ExamRoomRequirement
from staff.models import Staff

PUBLISHED_MESSAGE = 'Published rosters cannot be changed. Create a new version instead.'


class ImmutableRosterError(Exception):
    """Raised when someone tries to change a published roster or an audit entry."""


class Roster(models.Model):
    """One version of the duty roster: a draft (editable) or published (frozen)."""

    DRAFT = 'draft'
    PUBLISHED = 'published'
    STATUS_CHOICES = [(DRAFT, 'Draft'), (PUBLISHED, 'Published')]

    version_number = models.PositiveIntegerField(unique=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=DRAFT)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='rosters_created',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    published_at = models.DateTimeField(null=True, blank=True)
    based_on = models.ForeignKey(
        'self', null=True, blank=True, on_delete=models.SET_NULL, related_name='revisions',
    )

    class Meta:
        ordering = ['-version_number']
        constraints = [
            models.CheckConstraint(
                condition=Q(status='draft') | Q(published_at__isnull=False),
                name='published_roster_has_timestamp',
            ),
        ]

    def _is_published_in_database(self):
        return bool(self.pk) and Roster.objects.filter(pk=self.pk, status=Roster.PUBLISHED).exists()

    def save(self, *args, **kwargs):
        # The draft -> published change is allowed because the database row is still a draft.
        if self._is_published_in_database():
            raise ImmutableRosterError(PUBLISHED_MESSAGE)
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self._is_published_in_database():
            raise ImmutableRosterError(PUBLISHED_MESSAGE)
        return super().delete(*args, **kwargs)

    def __str__(self):
        return f'Roster v{self.version_number} ({self.get_status_display()})'


class SlotSnapshot(models.Model):
    """Copy of the examination details, so a roster never changes if the exam is edited later.

    Both children have a `roster` field; they share the rule that rows of a
    published roster can never be saved or deleted.
    """

    course_name = models.CharField(max_length=150)
    exam_date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    room_name = models.CharField(max_length=50)
    duration_minutes = models.PositiveIntegerField()

    class Meta:
        abstract = True

    def _ensure_roster_is_draft(self):
        if Roster.objects.filter(pk=self.roster_id, status=Roster.PUBLISHED).exists():
            raise ImmutableRosterError(PUBLISHED_MESSAGE)

    def save(self, *args, **kwargs):
        self._ensure_roster_is_draft()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        self._ensure_roster_is_draft()
        return super().delete(*args, **kwargs)


class Allocation(SlotSnapshot):
    """One staff member assigned to one room of one examination in one roster."""

    roster = models.ForeignKey(Roster, on_delete=models.CASCADE, related_name='allocations')
    requirement = models.ForeignKey(
        ExamRoomRequirement, on_delete=models.PROTECT, related_name='allocations',
    )
    staff = models.ForeignKey(Staff, on_delete=models.PROTECT, related_name='allocations')

    class Meta:
        ordering = ['exam_date', 'start_time', 'room_name', 'staff__full_name']
        constraints = [
            models.UniqueConstraint(
                fields=['roster', 'requirement', 'staff'],
                name='unique_staff_per_requirement',
            ),
        ]

    def __str__(self):
        return f'{self.staff} - {self.course_name} / {self.room_name}'


class Vacancy(SlotSnapshot):
    """Positions that could not be filled for one room, with the reasons."""

    roster = models.ForeignKey(Roster, on_delete=models.CASCADE, related_name='vacancies')
    requirement = models.ForeignKey(
        ExamRoomRequirement, on_delete=models.PROTECT, related_name='vacancies',
    )
    missing_count = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    reason = models.TextField()

    class Meta:
        ordering = ['exam_date', 'start_time', 'room_name']
        verbose_name_plural = 'vacancies'
        constraints = [
            models.UniqueConstraint(
                fields=['roster', 'requirement'],
                name='unique_vacancy_per_requirement',
            ),
            models.CheckConstraint(
                condition=Q(missing_count__gte=1),
                name='vacancy_missing_at_least_one',
            ),
        ]

    def __str__(self):
        return f'{self.course_name} / {self.room_name}: {self.missing_count} vacant'


class AuditLog(models.Model):
    """Append-only record of who changed what, and when."""

    GENERATED = 'generated'
    REPLACED = 'replaced'
    ASSIGNED = 'assigned'
    REVISION = 'revision'
    PUBLISHED = 'published'
    ACTION_CHOICES = [
        (GENERATED, 'Draft generated'),
        (REPLACED, 'Staff replaced'),
        (ASSIGNED, 'Vacancy filled'),
        (REVISION, 'New version created'),
        (PUBLISHED, 'Roster published'),
    ]

    roster = models.ForeignKey(Roster, on_delete=models.CASCADE, related_name='audit_logs')
    action = models.CharField(max_length=20, choices=ACTION_CHOICES)
    previous_staff = models.ForeignKey(
        Staff, null=True, blank=True, on_delete=models.PROTECT, related_name='+',
    )
    new_staff = models.ForeignKey(
        Staff, null=True, blank=True, on_delete=models.PROTECT, related_name='+',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='audit_entries',
    )
    timestamp = models.DateTimeField(auto_now_add=True)
    description = models.TextField()

    class Meta:
        ordering = ['-timestamp', '-id']

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ImmutableRosterError('Audit log entries cannot be changed.')
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ImmutableRosterError('Audit log entries cannot be deleted.')

    def __str__(self):
        return f'{self.timestamp:%Y-%m-%d %H:%M} {self.get_action_display()}'