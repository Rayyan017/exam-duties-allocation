from dataclasses import dataclass, field

from .domain import Slot
from .validators import is_eligible, summarise_reasons


@dataclass
class VacancyResult:
    slot: Slot
    missing: int
    reason: str


@dataclass
class AllocationResult:
    assignments: list = field(default_factory=list)  # (Slot, staff_id) pairs
    vacancies: list = field(default_factory=list)    # VacancyResult items


def calculate_total_hours(staff):
    """Total allocated duty hours for one staff member."""
    return staff.total_minutes / 60


def select_staff(candidates):
    """Lowest workload first: total hours, then duty count, then id (repeatable)."""
    return min(candidates, key=lambda s: (s.total_minutes, s.duty_count, s.staff_id))


def generate_allocations(slots, staff_list):
    """Greedy allocation. Updates each StaffState as it assigns, so workload stays accurate."""
    result = AllocationResult()
    ordered = sorted(slots, key=lambda s: (s.start, s.end, s.room_name, s.requirement_id))

    for slot in ordered:
        filled = 0
        while filled < slot.required:
            candidates = [staff for staff in staff_list if is_eligible(staff, slot)]
            if not candidates:
                break  # never break a rule to fill a vacancy
            chosen = select_staff(candidates)
            chosen.assigned.append(slot)
            result.assignments.append((slot, chosen.staff_id))
            filled += 1

        if filled < slot.required:
            result.vacancies.append(VacancyResult(
                slot=slot,
                missing=slot.required - filled,
                reason=summarise_reasons(staff_list, slot),
            ))
    return result