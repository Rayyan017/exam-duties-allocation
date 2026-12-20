from datetime import date, datetime, time

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase

from exams.models import ExamSession

from .engine import generate_allocations
from .tests import dt, make_slot, make_state
from .validators import has_conflicting_duty, is_available


class BoundaryTests(SimpleTestCase):
    def test_exam_ending_exactly_when_another_starts_does_not_conflict(self):
        staff = make_state(1)
        staff.assigned.append(make_slot(1, (9, 0), (11, 0)))
        self.assertFalse(has_conflicting_duty(staff, make_slot(2, (11, 0), (13, 0))))

    def test_one_minute_of_overlap_is_a_conflict(self):
        staff = make_state(1)
        staff.assigned.append(make_slot(1, (9, 0), (11, 0)))
        self.assertTrue(has_conflicting_duty(staff, make_slot(2, (10, 59), (13, 0))))

    def test_unavailability_ending_when_the_exam_starts_does_not_block(self):
        staff = make_state(1, unavailable=[(dt(8), dt(9))])
        self.assertTrue(is_available(staff, make_slot(1, (9, 0), (12, 0))))

    def test_unavailability_starting_when_the_exam_ends_does_not_block(self):
        staff = make_state(1, unavailable=[(dt(12), dt(14))])
        self.assertTrue(is_available(staff, make_slot(1, (9, 0), (12, 0))))

    def test_one_minute_of_unavailability_inside_an_exam_blocks(self):
        staff = make_state(1, unavailable=[(dt(10, 30), dt(10, 31))])
        self.assertFalse(is_available(staff, make_slot(1, (9, 0), (12, 0))))

    def test_all_day_unavailability_blocks_a_late_evening_exam(self):
        all_day = (dt(0), datetime(2026, 12, 21, 23, 59, 59))
        staff = make_state(1, unavailable=[all_day])
        self.assertFalse(is_available(staff, make_slot(1, (20, 0), (23, 30))))

    def test_slot_duration_is_counted_in_minutes(self):
        self.assertEqual(make_slot(1, (9, 0), (9, 1)).minutes, 1)

    def test_required_equal_to_eligible_staff_gives_a_complete_roster(self):
        staff = [make_state(i) for i in (1, 2, 3)]
        result = generate_allocations([make_slot(1, required=3)], staff)
        self.assertEqual(len(result.assignments), 3)
        self.assertEqual(result.vacancies, [])

    def test_one_more_required_than_eligible_leaves_exactly_one_vacancy(self):
        staff = [make_state(i) for i in (1, 2, 3)]
        result = generate_allocations([make_slot(1, required=4)], staff)
        self.assertEqual(len(result.assignments), 3)
        self.assertEqual(result.vacancies[0].missing, 1)

    def test_duty_limit_is_enforced_at_exactly_the_limit(self):
        staff = make_state(1, max_duties=2)
        slots = [make_slot(1, (9, 0), (10, 0)),
                 make_slot(2, (11, 0), (12, 0)),
                 make_slot(3, (13, 0), (14, 0))]
        result = generate_allocations(slots, [staff])
        self.assertEqual(staff.duty_count, 2)
        self.assertEqual(len(result.vacancies), 1)

    def test_zero_duty_limit_means_never_assigned(self):
        staff = make_state(1, max_duties=0)
        result = generate_allocations([make_slot(1)], [staff])
        self.assertEqual(result.assignments, [])
        self.assertEqual(result.vacancies[0].missing, 1)

    def test_per_day_limit_boundary(self):
        staff = make_state(1, max_duties=5, max_per_day=2)
        slots = [make_slot(1, (8, 0), (9, 0)),
                 make_slot(2, (10, 0), (11, 0)),
                 make_slot(3, (12, 0), (13, 0))]
        result = generate_allocations(slots, [staff])
        self.assertEqual(staff.duty_count, 2)
        self.assertEqual(len(result.vacancies), 1)

    def test_no_slots_gives_an_empty_result(self):
        result = generate_allocations([], [make_state(1)])
        self.assertEqual(result.assignments, [])
        self.assertEqual(result.vacancies, [])

    def test_no_staff_leaves_every_position_vacant(self):
        result = generate_allocations([make_slot(1, required=2)], [])
        self.assertEqual(result.vacancies[0].missing, 2)
        self.assertIn('No eligible staff left.', result.vacancies[0].reason)

    def test_equal_workload_ties_go_to_the_lowest_staff_id(self):
        staff = [make_state(3), make_state(1), make_state(2)]
        result = generate_allocations([make_slot(1)], staff)
        self.assertEqual([staff_id for _, staff_id in result.assignments], [1])


class ExamTimeBoundaryTests(TestCase):
    def test_an_exam_cannot_cross_midnight(self):
        exam = ExamSession(
            course_name='Late', exam_date=date(2026, 12, 21),
            start_time=time(23, 0), end_time=time(0, 30),
        )
        with self.assertRaises(ValidationError):
            exam.full_clean()

    def test_a_one_minute_exam_is_valid(self):
        exam = ExamSession(
            course_name='Short', exam_date=date(2026, 12, 21),
            start_time=time(9, 0), end_time=time(9, 1),
        )
        exam.full_clean()  # raises ValidationError if invalid