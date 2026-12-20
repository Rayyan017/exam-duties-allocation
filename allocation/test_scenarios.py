import random
from datetime import date, datetime, time

from django.contrib.auth import get_user_model
from django.test import TestCase

from exams.models import ExamRoomRequirement, ExamSession, Room
from staff.models import Availability, Staff

from .domain import has_overlap
from .models import Roster
from .services import RosterError, generate_draft_roster, replace_staff, workload_summary
from .tests import make_coordinator, make_requirement, make_staff_member

User = get_user_model()


def span(duty):
    """Start and end of a saved duty as datetimes."""
    return (datetime.combine(duty.exam_date, duty.start_time),
            datetime.combine(duty.exam_date, duty.end_time))


def assert_roster_is_valid(test, roster):
    """Check the business rules against a saved roster."""
    per_staff = {}
    for allocation in roster.allocations.select_related('staff'):
        per_staff.setdefault(allocation.staff, []).append(allocation)

    for staff, duties in per_staff.items():
        test.assertTrue(staff.is_active, f'{staff} is inactive but assigned')
        test.assertLessEqual(len(duties), staff.max_duties, f'{staff} exceeds the duty limit')
        if staff.max_duties_per_day is not None:
            per_day = {}
            for duty in duties:
                per_day[duty.exam_date] = per_day.get(duty.exam_date, 0) + 1
            for count in per_day.values():
                test.assertLessEqual(count, staff.max_duties_per_day)
        for index, first in enumerate(duties):
            for second in duties[index + 1:]:
                test.assertFalse(has_overlap(*span(first), *span(second)),
                                 f'{staff} has overlapping duties')
        for window in staff.unavailability.all():
            window_span = (datetime.combine(window.date, window.start_time),
                           datetime.combine(window.date, window.end_time))
            for duty in duties:
                test.assertFalse(has_overlap(*span(duty), *window_span),
                                 f'{staff} is assigned while unavailable')

    # Every position is either filled or shown as a vacancy.
    for requirement in ExamRoomRequirement.objects.all():
        assigned = roster.allocations.filter(requirement=requirement).count()
        vacancy = roster.vacancies.filter(requirement=requirement).first()
        missing = vacancy.missing_count if vacancy else 0
        test.assertEqual(assigned + missing, requirement.required_invigilators)


class ScenarioTests(TestCase):
    """The seven validation scenarios required by the CEP."""

    def setUp(self):
        self.coord = make_coordinator()

    def test_scenario_1_complete_roster(self):
        for name in ('ali', 'bilal', 'hina', 'sana', 'zara'):
            make_staff_member(name)
        make_requirement(course='A', room_name='Room 101', required=2)
        make_requirement(course='B', room_name='Room 102', day=date(2026, 12, 22), required=3)
        roster = generate_draft_roster(self.coord)
        self.assertEqual(roster.vacancies.count(), 0)
        self.assertEqual(roster.allocations.count(), 5)
        assert_roster_is_valid(self, roster)

    def test_scenario_2_partially_overlapping_duties(self):
        make_staff_member('ali')
        make_staff_member('bilal')
        make_requirement(course='A', room_name='Room 101',
                         start=time(9, 0), end=time(12, 0), required=1)
        make_requirement(course='B', room_name='Room 102',
                         start=time(11, 0), end=time(13, 0), required=1)
        roster = generate_draft_roster(self.coord)
        staff_a = roster.allocations.get(course_name='A').staff
        staff_b = roster.allocations.get(course_name='B').staff
        self.assertNotEqual(staff_a, staff_b)
        assert_roster_is_valid(self, roster)

    def test_scenario_3_unavailable_staff(self):
        ali = make_staff_member('ali')
        bilal = make_staff_member('bilal')
        Availability.objects.create(
            staff=ali, date=date(2026, 12, 21), start_time=time(8, 0), end_time=time(10, 0),
        )
        make_requirement(required=1)  # 09:00-12:00 partly overlaps Ali's window
        roster = generate_draft_roster(self.coord)
        self.assertEqual(roster.allocations.get().staff, bilal)
        assert_roster_is_valid(self, roster)

    def test_scenario_4_staff_shortage(self):
        make_staff_member('ali')
        make_staff_member('bilal')
        make_requirement(required=3)
        roster = generate_draft_roster(self.coord)
        self.assertEqual(roster.allocations.count(), 2)
        vacancy = roster.vacancies.get()
        self.assertEqual(vacancy.missing_count, 1)
        self.assertTrue(vacancy.reason)
        assert_roster_is_valid(self, roster)

    def test_scenario_5_maximum_duty_limits(self):
        ali = make_staff_member('ali', max_duties=2)
        for day in (21, 22, 23):
            make_requirement(course=f'Day {day}', day=date(2026, 12, day), required=1)
        roster = generate_draft_roster(self.coord)
        self.assertEqual(roster.allocations.filter(staff=ali).count(), 2)
        self.assertEqual(roster.vacancies.get().missing_count, 1)
        assert_roster_is_valid(self, roster)

    def test_scenario_6_workload_totals(self):
        make_staff_member('ali')
        make_staff_member('bilal')
        make_requirement(course='A', required=1)  # 3 hours
        make_requirement(course='B', room_name='Room 102', day=date(2026, 12, 22),
                         start=time(9, 0), end=time(10, 30), required=1)  # 1.5 hours
        roster = generate_draft_roster(self.coord)
        summary = {row['staff'].full_name: row for row in workload_summary(roster)}
        self.assertEqual(summary['Ali']['hours'], 3.0)
        self.assertEqual(summary['Bilal']['hours'], 1.5)  # the second duty goes to the lighter load
        self.assertEqual(sum(row['duties'] for row in summary.values()), 2)
        self.assertEqual(sum(row['hours'] for row in summary.values()), 4.5)

    def test_scenario_7_replacement_that_introduces_a_conflict(self):
        ali = make_staff_member('ali')
        bilal = make_staff_member('bilal')
        make_requirement(course='A', room_name='Room 101',
                         start=time(9, 0), end=time(12, 0), required=1)
        make_requirement(course='B', room_name='Room 102',
                         start=time(11, 0), end=time(13, 0), required=1)
        roster = generate_draft_roster(self.coord)
        exam_b = roster.allocations.get(course_name='B')
        self.assertEqual(exam_b.staff, bilal)
        with self.assertRaises(RosterError) as context:
            replace_staff(exam_b, ali, self.coord)
        self.assertIn('overlaps', str(context.exception))
        exam_b.refresh_from_db()
        self.assertEqual(exam_b.staff, bilal)  # nothing was saved


class InvariantTests(TestCase):
    """Generate rosters from random (but repeatable) data and check every rule."""

    def wipe(self):
        Roster.objects.all().delete()
        ExamSession.objects.all().delete()
        Room.objects.all().delete()
        User.objects.filter(staff_member__isnull=False).delete()

    def build_random_dataset(self, seed):
        rng = random.Random(seed)
        members = []
        for number in range(25):
            user = User.objects.create(username=f'user{number}')
            members.append(Staff.objects.create(
                user=user, full_name=f'Staff {number:02d}', department='SE',
                max_duties=rng.randint(0, 4),
                max_duties_per_day=rng.choice([None, 1, 2]),
                is_active=rng.random() > 0.1,
            ))
        for member in members:
            if rng.random() < 0.4:
                hour = rng.randint(8, 14)
                Availability.objects.create(
                    staff=member, date=date(2026, 12, rng.randint(21, 23)),
                    start_time=time(hour, 0), end_time=time(hour + rng.randint(1, 3), 0),
                )
        rooms = [Room.objects.create(name=f'Room {n}', capacity=30) for n in range(5)]
        for index in range(10):
            hour = rng.randint(8, 13)
            exam = ExamSession.objects.create(
                course_name=f'Course {index}', exam_date=date(2026, 12, rng.randint(21, 23)),
                start_time=time(hour, 0), end_time=time(hour + rng.randint(1, 3), 0),
            )
            for room in rng.sample(rooms, rng.randint(1, 3)):
                ExamRoomRequirement.objects.create(
                    session=exam, room=room, required_invigilators=rng.randint(1, 4),
                )

    def test_random_datasets_never_violate_the_rules(self):
        coord = make_coordinator()
        for seed in (1, 2, 3, 4, 5):
            with self.subTest(seed=seed):
                self.wipe()
                self.build_random_dataset(seed)
                roster = generate_draft_roster(coord)
                self.assertGreater(roster.allocations.count(), 0)
                assert_roster_is_valid(self, roster)