from datetime import date, datetime, time
from time import perf_counter

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import UserProfile
from exams.models import ExamRoomRequirement, ExamSession, Room
from staff.models import Availability, Staff

from .domain import Slot, StaffState, has_overlap
from .engine import calculate_total_hours, generate_allocations
from .models import Allocation, Roster
from .services import (
    AllocationError, build_roster_rows, generate_draft_roster, workload_summary,
)
from .validators import (
    ALREADY_ASSIGNED, INACTIVE, check_eligibility, has_conflicting_duty,
    has_reached_limit, is_available, is_eligible,
)

User = get_user_model()
PASSWORD = 'Test-pass-12345'


# ---------- helpers for the pure (no database) tests ----------

def dt(hour, minute=0, day=21):
    return datetime(2026, 12, day, hour, minute)


def make_slot(requirement_id=1, start=(9, 0), end=(12, 0), required=1,
              room='Room 101', day=21):
    return Slot(
        requirement_id=requirement_id, course_name='Course', room_name=room,
        start=dt(*start, day=day), end=dt(*end, day=day), required=required,
    )


def make_state(staff_id=1, max_duties=5, max_per_day=None, is_active=True, unavailable=None):
    return StaffState(
        staff_id=staff_id, name=f'Staff {staff_id}', max_duties=max_duties,
        max_per_day=max_per_day, is_active=is_active, unavailable=unavailable or [],
    )


# ---------- helpers for the database tests ----------

def make_coordinator(username='coord'):
    user = User.objects.create_user(username, password=PASSWORD)
    user.profile.role = UserProfile.COORDINATOR
    user.profile.save()
    return user


def make_staff_member(username, max_duties=5, **extra):
    user = User.objects.create_user(username, password=PASSWORD)
    return Staff.objects.create(
        user=user, full_name=username.title(), department='SE',
        max_duties=max_duties, **extra,
    )


def make_requirement(course='Software Construction', room_name='Room 101',
                     day=date(2026, 12, 21), start=time(9, 0), end=time(12, 0), required=2):
    exam = ExamSession.objects.create(
        course_name=course, exam_date=day, start_time=start, end_time=end,
    )
    room, _ = Room.objects.get_or_create(name=room_name, defaults={'capacity': 40})
    return ExamRoomRequirement.objects.create(
        session=exam, room=room, required_invigilators=required,
    )


class OverlapTests(SimpleTestCase):
    def test_partial_overlap_is_detected(self):
        self.assertTrue(has_overlap(dt(9), dt(11), dt(10), dt(12)))

    def test_identical_times_overlap(self):
        self.assertTrue(has_overlap(dt(9), dt(11), dt(9), dt(11)))

    def test_contained_range_overlaps(self):
        self.assertTrue(has_overlap(dt(9), dt(12), dt(10), dt(11)))

    def test_back_to_back_does_not_overlap(self):
        self.assertFalse(has_overlap(dt(9), dt(11), dt(11), dt(13)))

    def test_separate_ranges_do_not_overlap(self):
        self.assertFalse(has_overlap(dt(9), dt(10), dt(13), dt(14)))


class ValidatorTests(SimpleTestCase):
    def test_partially_overlapping_unavailability_blocks(self):
        staff = make_state(unavailable=[(dt(8), dt(10))])
        self.assertFalse(is_available(staff, make_slot(start=(9, 0), end=(12, 0))))

    def test_unavailability_on_another_day_does_not_block(self):
        staff = make_state(unavailable=[(dt(8, day=20), dt(18, day=20))])
        self.assertTrue(is_available(staff, make_slot()))

    def test_partially_overlapping_duty_conflicts(self):
        staff = make_state()
        staff.assigned.append(make_slot(1, (9, 0), (12, 0)))
        self.assertTrue(has_conflicting_duty(staff, make_slot(2, (11, 0), (13, 0))))

    def test_back_to_back_duties_do_not_conflict(self):
        staff = make_state()
        staff.assigned.append(make_slot(1, (9, 0), (11, 0)))
        self.assertFalse(has_conflicting_duty(staff, make_slot(2, (11, 0), (13, 0))))

    def test_total_limit_reached(self):
        staff = make_state(max_duties=1)
        staff.assigned.append(make_slot(1, (9, 0), (10, 0)))
        self.assertTrue(has_reached_limit(staff, make_slot(2, (13, 0), (14, 0), day=22)))

    def test_per_day_limit_reached(self):
        staff = make_state(max_per_day=1)
        staff.assigned.append(make_slot(1, (9, 0), (10, 0)))
        self.assertTrue(has_reached_limit(staff, make_slot(2, (13, 0), (14, 0))))

    def test_per_day_limit_does_not_block_another_day(self):
        staff = make_state(max_per_day=1)
        staff.assigned.append(make_slot(1, (9, 0), (10, 0)))
        self.assertFalse(has_reached_limit(staff, make_slot(2, (9, 0), (10, 0), day=22)))

    def test_inactive_staff_reason(self):
        self.assertEqual(check_eligibility(make_state(is_active=False), make_slot()), INACTIVE)

    def test_already_assigned_reason(self):
        staff = make_state()
        staff.assigned.append(make_slot(1))
        self.assertEqual(check_eligibility(staff, make_slot(1)), ALREADY_ASSIGNED)

    def test_free_staff_is_eligible(self):
        self.assertTrue(is_eligible(make_state(), make_slot()))


class EngineTests(SimpleTestCase):
    def assigned_ids(self, result, requirement_id):
        return [sid for slot, sid in result.assignments if slot.requirement_id == requirement_id]

    def test_complete_roster_when_enough_staff(self):
        staff = [make_state(1), make_state(2), make_state(3)]
        result = generate_allocations([make_slot(1, required=2)], staff)
        self.assertEqual(result.vacancies, [])
        self.assertEqual(len(set(self.assigned_ids(result, 1))), 2)

    def test_lowest_workload_staff_is_chosen(self):
        busy, free = make_state(1), make_state(2)
        busy.assigned.append(make_slot(99, (13, 0), (16, 0), day=20))  # 3 hours already
        result = generate_allocations([make_slot(1)], [busy, free])
        self.assertEqual(self.assigned_ids(result, 1), [2])

    def test_duty_count_breaks_ties_between_equal_hours(self):
        many, few = make_state(1), make_state(2)
        many.assigned += [make_slot(90, (8, 0), (9, 0), day=19),
                          make_slot(91, (8, 0), (9, 0), day=20)]   # 2 duties, 2 hours
        few.assigned.append(make_slot(92, (8, 0), (10, 0), day=20))  # 1 duty, 2 hours
        result = generate_allocations([make_slot(1)], [many, few])
        self.assertEqual(self.assigned_ids(result, 1), [2])

    def test_partially_overlapping_exams_use_different_staff(self):
        staff = [make_state(1), make_state(2)]
        slots = [make_slot(1, (9, 0), (12, 0)),
                 make_slot(2, (11, 0), (13, 0), room='Room 102')]
        result = generate_allocations(slots, staff)
        self.assertEqual(result.vacancies, [])
        self.assertNotEqual(self.assigned_ids(result, 1), self.assigned_ids(result, 2))

    def test_overlapping_exams_with_one_staff_leave_a_vacancy(self):
        slots = [make_slot(1, (9, 0), (12, 0)),
                 make_slot(2, (11, 0), (13, 0), room='Room 102')]
        result = generate_allocations(slots, [make_state(1)])
        self.assertEqual(len(result.vacancies), 1)
        self.assertEqual(result.vacancies[0].slot.requirement_id, 2)

    def test_unavailable_staff_are_never_assigned(self):
        away = make_state(1, unavailable=[(dt(8), dt(10))])
        result = generate_allocations([make_slot(1)], [away, make_state(2)])
        self.assertEqual(self.assigned_ids(result, 1), [2])

    def test_shortage_creates_vacancy_with_reasons(self):
        away = make_state(1, unavailable=[(dt(8), dt(10))])
        result = generate_allocations([make_slot(1, required=2)], [away, make_state(2)])
        self.assertEqual(len(self.assigned_ids(result, 1)), 1)
        vacancy = result.vacancies[0]
        self.assertEqual(vacancy.missing, 1)
        self.assertIn('Unavailable', vacancy.reason)

    def test_max_duty_limit_is_respected(self):
        staff = make_state(1, max_duties=1)
        slots = [make_slot(1, (9, 0), (10, 0)), make_slot(2, (13, 0), (14, 0))]
        result = generate_allocations(slots, [staff])
        self.assertEqual(staff.duty_count, 1)
        self.assertEqual(len(result.vacancies), 1)
        self.assertIn('limit', result.vacancies[0].reason)

    def test_per_day_limit_is_respected(self):
        staff = make_state(1, max_duties=5, max_per_day=1)
        slots = [make_slot(1, (9, 0), (10, 0)),
                 make_slot(2, (13, 0), (14, 0)),
                 make_slot(3, (9, 0), (10, 0), day=22)]
        result = generate_allocations(slots, [staff])
        self.assertEqual(staff.duty_count, 2)
        self.assertEqual([v.slot.requirement_id for v in result.vacancies], [2])

    def test_staff_never_assigned_twice_to_same_requirement(self):
        result = generate_allocations([make_slot(1, required=3)],
                                      [make_state(1), make_state(2)])
        self.assertEqual(sorted(self.assigned_ids(result, 1)), [1, 2])
        self.assertEqual(result.vacancies[0].missing, 1)

    def test_slots_are_processed_chronologically(self):
        staff = make_state(1, max_duties=1)
        later = make_slot(1, (13, 0), (14, 0))
        earlier = make_slot(2, (9, 0), (10, 0))
        result = generate_allocations([later, earlier], [staff])
        self.assertEqual(self.assigned_ids(result, 2), [1])
        self.assertEqual(result.vacancies[0].slot.requirement_id, 1)

    def test_workload_is_tracked_during_generation(self):
        staff = make_state(1)
        generate_allocations(
            [make_slot(1, (9, 0), (12, 0)), make_slot(2, (13, 0), (14, 30))], [staff],
        )
        self.assertEqual(staff.total_minutes, 270)
        self.assertEqual(calculate_total_hours(staff), 4.5)

    def test_calculate_total_hours(self):
        staff = make_state(1)
        staff.assigned.append(make_slot(1, (9, 0), (12, 30)))
        self.assertEqual(calculate_total_hours(staff), 3.5)

    def test_generation_is_repeatable(self):
        def run():
            staff = [make_state(i) for i in range(1, 6)]
            slots = [make_slot(1, required=2),
                     make_slot(2, (11, 0), (13, 0), room='Room 102', required=2)]
            result = generate_allocations(slots, staff)
            return [(slot.requirement_id, sid) for slot, sid in result.assignments]
        self.assertEqual(run(), run())

    def test_performance_target(self):
        """Target: 100 staff, 50 room requirements, 20 sessions in under 3 seconds."""
        staff = [make_state(i, max_duties=5) for i in range(1, 101)]
        times = [((9, 0), (12, 0)), ((10, 0), (13, 0)), ((13, 0), (15, 0)), ((14, 0), (16, 0))]
        slots = []
        for session in range(20):
            day = 21 + session // 4
            start, end = times[session % 4]
            room_count = 3 if session % 2 == 0 else 2
            for room in range(room_count):
                slots.append(make_slot(len(slots) + 1, start, end, required=2,
                                       room=f'Room {room}', day=day))
        started = perf_counter()
        result = generate_allocations(slots, staff)
        elapsed = perf_counter() - started
        self.assertEqual(len(slots), 50)
        self.assertEqual(result.vacancies, [])
        self.assertLess(elapsed, 3.0)


class ServiceTests(TestCase):
    def setUp(self):
        self.coord = make_coordinator()

    def test_generate_saves_allocations_and_vacancies(self):
        make_staff_member('ali')
        make_staff_member('bilal')
        requirement = make_requirement(required=3)
        roster = generate_draft_roster(self.coord)
        self.assertEqual(roster.status, Roster.DRAFT)
        self.assertEqual(roster.version_number, 1)
        self.assertEqual(roster.allocations.count(), 2)
        vacancy = roster.vacancies.get()
        self.assertEqual(vacancy.missing_count, 1)
        self.assertEqual(vacancy.requirement_id, requirement.pk)
        allocation = roster.allocations.first()
        self.assertEqual(allocation.course_name, 'Software Construction')
        self.assertEqual(allocation.room_name, 'Room 101')
        self.assertEqual(allocation.duration_minutes, 180)
        self.assertEqual(allocation.exam_date, date(2026, 12, 21))

    def test_regenerating_replaces_the_draft(self):
        make_staff_member('ali')
        make_requirement(required=1)
        generate_draft_roster(self.coord)
        generate_draft_roster(self.coord)
        self.assertEqual(Roster.objects.count(), 1)
        self.assertEqual(Allocation.objects.count(), 1)

    def test_published_roster_survives_regeneration(self):
        make_staff_member('ali')
        make_requirement(required=1)
        published = Roster.objects.create(
            version_number=1, status=Roster.PUBLISHED,
            created_by=self.coord, published_at=timezone.now(),
        )
        roster = generate_draft_roster(self.coord)
        self.assertEqual(roster.version_number, 2)
        self.assertTrue(Roster.objects.filter(pk=published.pk).exists())

    def test_inactive_staff_are_not_assigned(self):
        make_staff_member('ali', is_active=False)
        bilal = make_staff_member('bilal')
        make_requirement(required=2)
        roster = generate_draft_roster(self.coord)
        self.assertEqual(list(roster.allocations.values_list('staff_id', flat=True)), [bilal.pk])
        self.assertEqual(roster.vacancies.get().missing_count, 1)

    def test_unavailable_staff_in_database_are_not_assigned(self):
        ali = make_staff_member('ali')
        bilal = make_staff_member('bilal')
        make_requirement(required=1)  # 09:00-12:00
        Availability.objects.create(
            staff=ali, date=date(2026, 12, 21), start_time=time(8, 0), end_time=time(10, 0),
        )
        roster = generate_draft_roster(self.coord)
        self.assertEqual(roster.allocations.get().staff_id, bilal.pk)

    def test_no_requirements_raises_error(self):
        make_staff_member('ali')
        with self.assertRaises(AllocationError):
            generate_draft_roster(self.coord)

    def test_no_active_staff_raises_error(self):
        make_requirement()
        with self.assertRaises(AllocationError):
            generate_draft_roster(self.coord)

    def test_rows_include_a_fully_vacant_requirement(self):
        make_staff_member('ali', max_duties=0)
        make_requirement(required=2)
        roster = generate_draft_roster(self.coord)
        rows = build_roster_rows(roster)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['staff'], [])
        self.assertEqual(rows[0]['missing'], 2)
        self.assertEqual(rows[0]['required'], 2)

    def test_workload_summary_reports_hours(self):
        make_staff_member('ali')
        make_requirement(required=1)  # 3 hours
        roster = generate_draft_roster(self.coord)
        summary = workload_summary(roster)
        self.assertEqual(summary[0]['duties'], 1)
        self.assertEqual(summary[0]['hours'], 3.0)

    def test_max_duty_limit_applies_to_database_staff(self):
        make_staff_member('ali', max_duties=1)
        make_requirement(course='A', day=date(2026, 12, 21), required=1)
        make_requirement(course='B', day=date(2026, 12, 22), required=1)
        roster = generate_draft_roster(self.coord)
        self.assertEqual(roster.allocations.count(), 1)
        self.assertEqual(roster.vacancies.get().missing_count, 1)

    def test_database_rejects_duplicate_allocation(self):
        ali = make_staff_member('ali')
        requirement = make_requirement(required=1)
        roster = generate_draft_roster(self.coord)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Allocation.objects.create(
                roster=roster, requirement=requirement, staff=ali,
                course_name='X', exam_date=date(2026, 12, 21),
                start_time=time(9, 0), end_time=time(12, 0),
                room_name='R', duration_minutes=180,
            )


class AllocationViewTests(TestCase):
    def setUp(self):
        self.coord = make_coordinator()
        self.client.login(username='coord', password=PASSWORD)

    def test_anonymous_user_is_redirected(self):
        self.client.logout()
        url = reverse('allocation:dashboard')
        response = self.client.get(url)
        self.assertRedirects(response, f"{reverse('accounts:login')}?next={url}")

    def test_staff_user_is_forbidden(self):
        make_staff_member('sara')
        self.client.logout()
        self.client.login(username='sara', password=PASSWORD)
        for name in ('allocation:dashboard', 'allocation:generate', 'allocation:discard'):
            with self.subTest(url=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403)

    def test_generate_requires_post(self):
        response = self.client.get(reverse('allocation:generate'))
        self.assertEqual(response.status_code, 405)

    def test_generate_warns_about_shortage(self):
        make_staff_member('ali')
        make_requirement(required=2)
        response = self.client.post(reverse('allocation:generate'), follow=True)
        self.assertContains(response, 'could not be filled')

    def test_dashboard_shows_vacancy_reason(self):
        make_staff_member('ali')
        make_requirement(required=2)
        self.client.post(reverse('allocation:generate'))
        response = self.client.get(reverse('allocation:dashboard'))
        self.assertContains(response, 'Already assigned')

    def test_generate_without_data_shows_error(self):
        response = self.client.post(reverse('allocation:generate'), follow=True)
        self.assertContains(response, 'Add at least')
        self.assertEqual(Roster.objects.count(), 0)

    def test_discard_removes_only_the_draft(self):
        make_staff_member('ali')
        make_requirement(required=1)
        self.client.post(reverse('allocation:generate'))
        published = Roster.objects.create(
            version_number=50, status=Roster.PUBLISHED,
            created_by=self.coord, published_at=timezone.now(),
        )
        self.client.post(reverse('allocation:discard'))
        self.assertEqual(Roster.objects.filter(status=Roster.DRAFT).count(), 0)
        self.assertTrue(Roster.objects.filter(pk=published.pk).exists())

    def test_coordinator_dashboard_shows_allocation_totals(self):
        make_staff_member('ali')
        make_requirement(required=2)
        self.client.post(reverse('allocation:generate'))
        response = self.client.get(reverse('accounts:coordinator_dashboard'))
        self.assertEqual(response.context['allocated'], 1)
        self.assertEqual(response.context['unfilled'], 1)

    def test_exam_with_allocations_cannot_be_deleted(self):
        make_staff_member('ali')
        requirement = make_requirement(required=1)
        generate_draft_roster(self.coord)
        self.client.post(reverse('exams:exam_delete', args=[requirement.session_id]))
        self.assertTrue(ExamSession.objects.filter(pk=requirement.session_id).exists())