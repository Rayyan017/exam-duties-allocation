from collections import Counter

from .domain import has_overlap

# Reasons shown to the coordinator when someone cannot take a duty.
INACTIVE = 'Inactive staff member'
ALREADY_ASSIGNED = 'Already assigned to this room'
UNAVAILABLE = 'Unavailable at this time'
OVERLAPPING = 'Overlapping duty'
LIMIT_REACHED = 'Duty limit reached'


def is_available(staff, slot):
    """False if any unavailable period overlaps the exam, even partially."""
    return not any(
        has_overlap(slot.start, slot.end, start, end) for start, end in staff.unavailable
    )


def has_conflicting_duty(staff, slot):
    """True if the staff member already has a duty that overlaps this slot."""
    return any(
        has_overlap(slot.start, slot.end, duty.start, duty.end) for duty in staff.assigned
    )


def is_assigned_to(staff, slot):
    """True if the staff member is already on this exact room requirement."""
    return any(duty.requirement_id == slot.requirement_id for duty in staff.assigned)


def has_reached_limit(staff, slot):
    """True if one more duty would exceed the total or the per-day limit."""
    if staff.duty_count >= staff.max_duties:
        return True
    if staff.max_per_day is not None:
        same_day = sum(1 for duty in staff.assigned if duty.day == slot.day)
        if same_day >= staff.max_per_day:
            return True
    return False


def check_eligibility(staff, slot):
    """Return the reason a staff member cannot take the slot, or None if eligible.

    The same function is used by automatic allocation and manual replacement,
    so both follow identical rules.
    """
    if not staff.is_active:
        return INACTIVE
    if is_assigned_to(staff, slot):
        return ALREADY_ASSIGNED
    if not is_available(staff, slot):
        return UNAVAILABLE
    if has_conflicting_duty(staff, slot):
        return OVERLAPPING
    if has_reached_limit(staff, slot):
        return LIMIT_REACHED
    return None


def is_eligible(staff, slot):
    return check_eligibility(staff, slot) is None


def summarise_reasons(staff_list, slot):
    """Count why each staff member is ineligible, e.g. 'Overlapping duty: 3'."""
    reasons = (check_eligibility(staff, slot) for staff in staff_list)
    counts = Counter(reason for reason in reasons if reason)
    if not counts:
        return 'No eligible staff left.'
    details = ', '.join(f'{reason}: {number}' for reason, number in counts.most_common())
    return f'No eligible staff left. {details}'