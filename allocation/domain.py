from dataclasses import dataclass, field
from datetime import datetime


def has_overlap(start1, end1, start2, end2):
    """True when two time ranges overlap. Ranges that only touch do not overlap."""
    return start1 < end2 and start2 < end1


@dataclass(frozen=True)
class Slot:
    """One room of one examination that needs invigilators (immutable)."""

    requirement_id: int
    course_name: str
    room_name: str
    start: datetime
    end: datetime
    required: int

    @property
    def minutes(self):
        return int((self.end - self.start).total_seconds() // 60)

    @property
    def day(self):
        return self.start.date()


@dataclass
class StaffState:
    """A staff member's limits and the duties given so far (mutable)."""

    staff_id: int
    name: str
    max_duties: int
    max_per_day: int | None = None
    is_active: bool = True
    unavailable: list = field(default_factory=list)  # (start, end) datetime pairs
    assigned: list = field(default_factory=list)     # Slots assigned so far

    @property
    def total_minutes(self):
        return sum(slot.minutes for slot in self.assigned)

    @property
    def duty_count(self):
        return len(self.assigned)