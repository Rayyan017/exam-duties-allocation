from datetime import datetime

from django.db import transaction
from django.db.models import Count, Max, Q, Sum

from exams.models import ExamRoomRequirement
from staff.models import Availability, Staff

from .domain import Slot, StaffState
from .engine import generate_allocations
from .models import Allocation, Roster, Vacancy


class AllocationError(Exception):
    """Raised when a roster cannot be generated (shown to the coordinator)."""


def load_slots():
    requirements = ExamRoomRequirement.objects.select_related('session', 'room')
    slots = []
    for req in requirements:
        session = req.session
        slots.append(Slot(
            requirement_id=req.pk,
            course_name=session.course_name,
            room_name=req.room.name,
            start=datetime.combine(session.exam_date, session.start_time),
            end=datetime.combine(session.exam_date, session.end_time),
            required=req.required_invigilators,
        ))
    return slots


def load_staff_states(active_only=True):
    members = Staff.objects.all()
    if active_only:
        members = members.filter(is_active=True)
    windows = {}
    for item in Availability.objects.all():
        windows.setdefault(item.staff_id, []).append((
            datetime.combine(item.date, item.start_time),
            datetime.combine(item.date, item.end_time),
        ))
    return [
        StaffState(
            staff_id=m.pk,
            name=m.full_name,
            max_duties=m.max_duties,
            max_per_day=m.max_duties_per_day,
            is_active=m.is_active,
            unavailable=windows.get(m.pk, []),
        )
        for m in members
    ]


def _snapshot(slot):
    return {
        'course_name': slot.course_name,
        'exam_date': slot.start.date(),
        'start_time': slot.start.time(),
        'end_time': slot.end.time(),
        'room_name': slot.room_name,
        'duration_minutes': slot.minutes,
    }


@transaction.atomic
def generate_draft_roster(user):
    """Run the algorithm and save the result as a new draft (replacing any old draft)."""
    slots = load_slots()
    if not slots:
        raise AllocationError('Add at least one examination room requirement before generating.')
    states = load_staff_states()
    if not states:
        raise AllocationError('Add at least one active staff member before generating.')

    result = generate_allocations(slots, states)

    Roster.objects.filter(status=Roster.DRAFT).delete()  # drafts are editable scratch work
    highest = Roster.objects.aggregate(top=Max('version_number'))['top'] or 0
    roster = Roster.objects.create(version_number=highest + 1, created_by=user)

    Allocation.objects.bulk_create([
        Allocation(roster=roster, requirement_id=slot.requirement_id,
                   staff_id=staff_id, **_snapshot(slot))
        for slot, staff_id in result.assignments
    ])
    Vacancy.objects.bulk_create([
        Vacancy(roster=roster, requirement_id=item.slot.requirement_id,
                missing_count=item.missing, reason=item.reason, **_snapshot(item.slot))
        for item in result.vacancies
    ])
    return roster


def discard_draft():
    """Delete the current draft. Published rosters are never deleted. Returns True if one existed."""
    drafts = Roster.objects.filter(status=Roster.DRAFT)
    existed = drafts.exists()
    drafts.delete()
    return existed


def current_roster():
    """The newest roster (highest version), or None."""
    return Roster.objects.first()


def roster_totals(roster):
    """(allocated duties, unfilled positions) for a roster."""
    if roster is None:
        return 0, 0
    allocated = roster.allocations.count()
    unfilled = roster.vacancies.aggregate(total=Sum('missing_count'))['total'] or 0
    return allocated, unfilled


def _empty_row(snapshot):
    return {
        'course_name': snapshot.course_name,
        'exam_date': snapshot.exam_date,
        'start_time': snapshot.start_time,
        'end_time': snapshot.end_time,
        'room_name': snapshot.room_name,
        'staff': [],
        'missing': 0,
        'reason': '',
    }


def build_roster_rows(roster):
    """One row per room: who is assigned, how many are missing and why."""
    rows = {}
    for allocation in roster.allocations.select_related('staff'):
        row = rows.setdefault(allocation.requirement_id, _empty_row(allocation))
        row['staff'].append(allocation.staff.full_name)
    for vacancy in roster.vacancies.all():
        row = rows.setdefault(vacancy.requirement_id, _empty_row(vacancy))
        row['missing'] = vacancy.missing_count
        row['reason'] = vacancy.reason
    for row in rows.values():
        row['required'] = len(row['staff']) + row['missing']
    return sorted(
        rows.values(),
        key=lambda r: (r['exam_date'], r['start_time'], r['end_time'], r['room_name']),
    )


def workload_summary(roster):
    """Duty count and total hours per staff member for a roster."""
    totals = {
        row['staff_id']: row
        for row in roster.allocations.order_by().values('staff_id').annotate(
            duties=Count('id'), minutes=Sum('duration_minutes'),
        )
    }
    members = Staff.objects.filter(Q(is_active=True) | Q(pk__in=totals.keys()))
    summary = []
    for member in members:
        row = totals.get(member.pk, {})
        summary.append({
            'staff': member,
            'duties': row.get('duties', 0),
            'hours': round((row.get('minutes') or 0) / 60, 2),
            'max_duties': member.max_duties,
        })
    return sorted(summary, key=lambda r: r['staff'].full_name)