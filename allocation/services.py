from datetime import datetime
from itertools import groupby

from django.db import transaction
from django.db.models import Count, Max, Q, Sum
from django.utils import timezone

from exams.models import ExamRoomRequirement
from notifications.services import notify_roster_published
from staff.models import Availability, Staff

from .domain import Slot, StaffState
from .engine import generate_allocations
from .models import Allocation, AuditLog, Roster, Vacancy
from .validators import describe_ineligibility

SNAPSHOT_FIELDS = (
    'course_name', 'exam_date', 'start_time', 'end_time', 'room_name', 'duration_minutes',
)


class AllocationError(Exception):
    """Raised when a roster cannot be generated (shown to the coordinator)."""


class RosterError(Exception):
    """Raised when a roster action is not allowed (shown to the coordinator)."""


# ---------- loading data for the engine ----------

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


# ---------- small helpers ----------

def _snapshot(slot):
    return {
        'course_name': slot.course_name,
        'exam_date': slot.start.date(),
        'start_time': slot.start.time(),
        'end_time': slot.end.time(),
        'room_name': slot.room_name,
        'duration_minutes': slot.minutes,
    }


def _clone(item):
    """The snapshot fields of an Allocation or Vacancy, ready to copy."""
    return {name: getattr(item, name) for name in SNAPSHOT_FIELDS}


def _describe(item):
    return (f'{item.course_name}, {item.room_name}, {item.exam_date:%d %b %Y} '
            f'{item.start_time:%H:%M}-{item.end_time:%H:%M}')


def _next_version():
    highest = Roster.objects.aggregate(top=Max('version_number'))['top'] or 0
    return highest + 1


def latest_published_roster():
    return Roster.objects.filter(status=Roster.PUBLISHED).first()


def _new_draft(user, based_on):
    """Create the next empty draft version."""
    return Roster.objects.create(
        version_number=_next_version(), created_by=user, based_on=based_on,
    )


def _log(roster, action, user, description, previous_staff=None, new_staff=None):
    """The single place where audit entries are written."""
    return AuditLog.objects.create(
        roster=roster, action=action, user=user, description=description,
        previous_staff=previous_staff, new_staff=new_staff,
    )


# ---------- generating a draft ----------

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
    roster = _new_draft(user, based_on=latest_published_roster())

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
    vacant = sum(item.missing for item in result.vacancies)
    _log(roster, AuditLog.GENERATED, user,
         f'Draft version {roster.version_number} generated automatically: '
         f'{len(result.assignments)} assigned, {vacant} vacant.')
    return roster


def discard_draft():
    """Delete the current draft. Published rosters are never deleted. Returns True if one existed."""
    drafts = Roster.objects.filter(status=Roster.DRAFT)
    existed = drafts.exists()
    drafts.delete()
    return existed


# ---------- editing a draft ----------

def _ensure_draft(roster):
    if roster.status != Roster.DRAFT:
        raise RosterError('Published rosters cannot be edited. Create a new version to make changes.')


def slot_from_snapshot(item):
    """Build an engine Slot from an Allocation or Vacancy."""
    return Slot(
        requirement_id=item.requirement_id,
        course_name=item.course_name,
        room_name=item.room_name,
        start=datetime.combine(item.exam_date, item.start_time),
        end=datetime.combine(item.exam_date, item.end_time),
        required=1,
    )


def staff_state_in_roster(member, roster):
    """The staff member's limits plus the duties they already hold in this roster."""
    member = Staff.objects.get(pk=member.pk)  # always use the current database values
    windows = [
        (datetime.combine(w.date, w.start_time), datetime.combine(w.date, w.end_time))
        for w in member.unavailability.all()
    ]
    assigned = [slot_from_snapshot(a) for a in roster.allocations.filter(staff=member)]
    return StaffState(
        staff_id=member.pk,
        name=member.full_name,
        max_duties=member.max_duties,
        max_per_day=member.max_duties_per_day,
        is_active=member.is_active,
        unavailable=windows,
        assigned=assigned,
    )


def _ensure_eligible(staff, roster, duty, rejection):
    """Raise RosterError unless `staff` may take `duty` (an Allocation or Vacancy).

    Manual replacement and vacancy filling use the same rules as automatic allocation.
    """
    problem = describe_ineligibility(
        staff_state_in_roster(staff, roster), slot_from_snapshot(duty),
    )
    if problem:
        raise RosterError(f'{rejection}: {problem}')


@transaction.atomic
def replace_staff(allocation, new_staff, user):
    """Replace the person on one duty, after the same checks automatic allocation uses."""
    roster = allocation.roster
    _ensure_draft(roster)
    if new_staff.pk == allocation.staff_id:
        raise RosterError('Choose a different staff member.')
    _ensure_eligible(new_staff, roster, allocation, 'Replacement rejected')

    previous = allocation.staff
    allocation.staff = new_staff
    allocation.save()
    _log(roster, AuditLog.REPLACED, user,
         f'{_describe(allocation)}: {previous.full_name} replaced by {new_staff.full_name}.',
         previous_staff=previous, new_staff=new_staff)
    return allocation


@transaction.atomic
def fill_vacancy(vacancy, staff, user):
    """Manually assign someone to one vacant position, using the same checks."""
    roster = vacancy.roster
    _ensure_draft(roster)
    _ensure_eligible(staff, roster, vacancy, 'Assignment rejected')

    Allocation.objects.create(
        roster=roster, requirement_id=vacancy.requirement_id, staff=staff, **_clone(vacancy),
    )
    description = f'{_describe(vacancy)}: {staff.full_name} assigned to a vacant position.'
    if vacancy.missing_count > 1:
        vacancy.missing_count -= 1
        vacancy.save()
    else:
        vacancy.delete()
    _log(roster, AuditLog.ASSIGNED, user, description, new_staff=staff)


# ---------- publishing and versions ----------

@transaction.atomic
def publish_roster(roster, user):
    """Freeze a draft. After this, no allocation of the roster can change."""
    _ensure_draft(roster)
    if not roster.allocations.exists() and not roster.vacancies.exists():
        raise RosterError('This roster is empty and cannot be published.')
    roster.status = Roster.PUBLISHED
    roster.published_at = timezone.now()
    roster.save()
    # Tell the affected staff (saved now, pushed live once the transaction commits).
    notified = notify_roster_published(roster)
    _log(roster, AuditLog.PUBLISHED, user,
         f'Version {roster.version_number} published. {notified} staff notified.')
    return roster


@transaction.atomic
def create_revision(user):
    """Copy the latest published roster into a new editable draft (the original stays untouched)."""
    source = latest_published_roster()
    if source is None:
        raise RosterError('There is no published roster to revise.')
    if Roster.objects.filter(status=Roster.DRAFT).exists():
        raise RosterError('A draft already exists. Publish or discard it first.')

    draft = _new_draft(user, based_on=source)
    Allocation.objects.bulk_create([
        Allocation(roster=draft, requirement_id=a.requirement_id, staff_id=a.staff_id, **_clone(a))
        for a in source.allocations.all()
    ])
    Vacancy.objects.bulk_create([
        Vacancy(roster=draft, requirement_id=v.requirement_id,
                missing_count=v.missing_count, reason=v.reason, **_clone(v))
        for v in source.vacancies.all()
    ])
    _log(draft, AuditLog.REVISION, user,
         f'Version {draft.version_number} created from published version {source.version_number}.')
    return draft


# ---------- reading rosters ----------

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


# How each grouping works: (key function, title function, ordering function).
_GROUPING = {
    'date': (
        lambda row: row['exam_date'],
        lambda value: value.strftime('%A, %d %B %Y'),
        lambda rows: rows,
    ),
    'room': (
        lambda row: row['room_name'],
        lambda value: value,
        lambda rows: sorted(
            rows, key=lambda r: (r['room_name'], r['exam_date'], r['start_time'])),
    ),
}


def _groups_by_staff(roster):
    groups = {}
    for a in roster.allocations.select_related('staff'):
        group = groups.setdefault(
            a.staff_id, {'title': a.staff.full_name, 'items': [], 'minutes': 0},
        )
        group['items'].append({
            'course_name': a.course_name, 'exam_date': a.exam_date,
            'start_time': a.start_time, 'end_time': a.end_time,
            'room_name': a.room_name, 'staff': [a.staff.full_name], 'missing': 0,
        })
        group['minutes'] += a.duration_minutes
    result = sorted(groups.values(), key=lambda g: g['title'])
    for group in result:
        group['items'].sort(key=lambda i: (i['exam_date'], i['start_time'], i['room_name']))
        hours = round(group['minutes'] / 60, 2)
        group['subtitle'] = f"{len(group['items'])} duties, {hours:g} hours"
    return result


def _groups_by_key(roster, by):
    key, title, order = _GROUPING.get(by, _GROUPING['room'])
    groups = []
    for value, items in groupby(order(build_roster_rows(roster)), key=key):
        items = list(items)
        vacant = sum(item['missing'] for item in items)
        groups.append({
            'title': title(value),
            'subtitle': f'{len(items)} room duties, {vacant} vacant',
            'items': items,
        })
    return groups


def roster_groups(roster, by):
    """Group a roster by 'room', 'date' or 'staff' for display (FR-10)."""
    if by == 'staff':
        return _groups_by_staff(roster)
    return _groups_by_key(roster, by)


def workload_summary(roster):
    """Duty count, total hours and the duties themselves, per staff member."""
    totals = {
        row['staff_id']: row
        for row in roster.allocations.order_by().values('staff_id').annotate(
            duties=Count('id'), minutes=Sum('duration_minutes'),
        )
    }
    by_staff = {}
    for allocation in roster.allocations.all():
        by_staff.setdefault(allocation.staff_id, []).append(allocation)

    members = Staff.objects.filter(Q(is_active=True) | Q(pk__in=totals.keys()))
    summary = []
    for member in members:
        row = totals.get(member.pk, {})
        summary.append({
            'staff': member,
            'duties': row.get('duties', 0),
            'hours': round((row.get('minutes') or 0) / 60, 2),
            'max_duties': member.max_duties,
            'assignments': by_staff.get(member.pk, []),
        })
    return sorted(summary, key=lambda r: r['staff'].full_name)


def duties_for_user(user):
    """(roster, duties, total hours) for the latest PUBLISHED roster: only this user's own duties."""
    roster = latest_published_roster()
    member = Staff.objects.filter(user=user).first()
    if roster is None or member is None:
        return roster, [], 0
    duties = list(roster.allocations.filter(staff=member))
    hours = round(sum(d.duration_minutes for d in duties) / 60, 2)
    return roster, duties, hours