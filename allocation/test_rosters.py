from datetime import date, time

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from exams.models import ExamRoomRequirement, ExamSession
from staff.models import Availability, Staff

from .domain import Slot
from .models import Allocation, AuditLog, ImmutableRosterError, Roster
from .services import (
    RosterError, create_revision, fill_vacancy, generate_draft_roster,
    publish_roster, replace_staff,
)
from .tests import PASSWORD, dt, make_coordinator, make_requirement, make_staff_member, make_state
from .validators import describe_ineligibility

User = get_user_model()


class DescribeIneligibilityTests(SimpleTestCase):
    def test_overlap_message_names_the_conflicting_duty(self):
        staff = make_state(1)
        staff.assigned.append(Slot(1, 'Exam A', 'Room 101', dt(9), dt(12), 1))
        message = describe_ineligibility(
            staff, Slot(2, 'Exam B', 'Room 102', dt(11), dt(13), 1),
        )
        self.assertIn('Exam A', message)
        self.assertIn('overlaps', message)

    def test_unavailable_message_gives_the_times(self):
        staff = make_state(1, unavailable=[(dt(8), dt(10))])
        message = describe_ineligibility(staff, Slot(1, 'Exam A', 'Room 101', dt(9), dt(12), 1))
        self.assertIn('unavailable', message)
        self.assertIn('08:00', message)
        self.assertIn('10:00', message)

    def test_eligible_staff_have_no_message(self):
        slot = Slot(1, 'Exam A', 'Room 101', dt(9), dt(12), 1)
        self.assertIsNone(describe_ineligibility(make_state(1), slot))


class ReplacementTests(TestCase):
    def setUp(self):
        self.coord = make_coordinator()
        self.ali = make_staff_member('ali')
        self.bilal = make_staff_member('bilal')

    def test_replacement_is_saved_and_logged(self):
        make_requirement(required=1)
        roster = generate_draft_roster(self.coord)
        allocation = roster.allocations.get()
        self.assertEqual(allocation.staff, self.ali)
        replace_staff(allocation, self.bilal, self.coord)
        allocation.refresh_from_db()
        self.assertEqual(allocation.staff, self.bilal)
        log = roster.audit_logs.get(action=AuditLog.REPLACED)
        self.assertEqual(log.previous_staff, self.ali)
        self.assertEqual(log.new_staff, self.bilal)
        self.assertEqual(log.user, self.coord)
        self.assertIn('Ali', log.description)

    def test_unavailable_replacement_is_rejected(self):
        make_requirement(required=1)  # 09:00-12:00 on 21 Dec
        roster = generate_draft_roster(self.coord)
        Availability.objects.create(
            staff=self.bilal, date=date(2026, 12, 21),
            start_time=time(8, 0), end_time=time(10, 0),
        )
        allocation = roster.allocations.get()
        with self.assertRaises(RosterError) as context:
            replace_staff(allocation, self.bilal, self.coord)
        self.assertIn('unavailable', str(context.exception))
        allocation.refresh_from_db()
        self.assertEqual(allocation.staff, self.ali)
        self.assertFalse(roster.audit_logs.filter(action=AuditLog.REPLACED).exists())

    def test_replacement_that_creates_a_conflict_is_rejected(self):
        make_requirement(course='Exam A', room_name='Room 101',
                         start=time(9, 0), end=time(12, 0), required=1)
        make_requirement(course='Exam B', room_name='Room 102',
                         start=time(11, 0), end=time(13, 0), required=1)
        roster = generate_draft_roster(self.coord)
        exam_b = roster.allocations.get(course_name='Exam B')
        self.assertEqual(exam_b.staff, self.bilal)
        with self.assertRaises(RosterError) as context:
            replace_staff(exam_b, self.ali, self.coord)
        self.assertIn('overlaps', str(context.exception))
        self.assertIn('Exam A', str(context.exception))
        exam_b.refresh_from_db()
        self.assertEqual(exam_b.staff, self.bilal)

    def test_replacement_over_the_duty_limit_is_rejected(self):
        Staff.objects.filter(pk=self.bilal.pk).update(max_duties=1)
        self.bilal.refresh_from_db()
        make_requirement(course='A', day=date(2026, 12, 21), required=1)
        make_requirement(course='B', day=date(2026, 12, 22), required=1)
        roster = generate_draft_roster(self.coord)
        duty_a = roster.allocations.get(course_name='A')
        duty_b = roster.allocations.get(course_name='B')
        self.assertEqual(duty_a.staff, self.ali)
        self.assertEqual(duty_b.staff, self.bilal)
        with self.assertRaises(RosterError) as context:
            replace_staff(duty_a, self.bilal, self.coord)
        self.assertIn('limit', str(context.exception))

    def test_inactive_replacement_is_rejected(self):
        make_requirement(required=1)
        roster = generate_draft_roster(self.coord)
        self.bilal.is_active = False
        self.bilal.save()
        with self.assertRaises(RosterError) as context:
            replace_staff(roster.allocations.get(), self.bilal, self.coord)
        self.assertIn('inactive', str(context.exception))

    def test_replacing_with_the_same_person_is_rejected(self):
        make_requirement(required=1)
        roster = generate_draft_roster(self.coord)
        with self.assertRaises(RosterError):
            replace_staff(roster.allocations.get(), self.ali, self.coord)

    def test_published_roster_cannot_be_edited(self):
        make_requirement(required=1)
        roster = generate_draft_roster(self.coord)
        publish_roster(roster, self.coord)
        allocation = Allocation.objects.select_related('roster').get(roster=roster)
        with self.assertRaises(RosterError):
            replace_staff(allocation, self.bilal, self.coord)


class ImmutabilityTests(TestCase):
    def setUp(self):
        self.coord = make_coordinator()
        self.ali = make_staff_member('ali')
        self.bilal = make_staff_member('bilal')
        make_requirement(required=1)
        self.roster = publish_roster(generate_draft_roster(self.coord), self.coord)
        self.allocation = self.roster.allocations.get()

    def test_published_roster_cannot_be_saved_again(self):
        with self.assertRaises(ImmutableRosterError):
            self.roster.save()

    def test_published_roster_cannot_be_deleted(self):
        with self.assertRaises(ImmutableRosterError):
            self.roster.delete()

    def test_published_allocation_cannot_be_edited(self):
        self.allocation.staff = self.bilal
        with self.assertRaises(ImmutableRosterError):
            self.allocation.save()

    def test_published_allocation_cannot_be_deleted(self):
        with self.assertRaises(ImmutableRosterError):
            self.allocation.delete()

    def test_cannot_add_allocation_to_published_roster(self):
        requirement = ExamRoomRequirement.objects.get()
        with self.assertRaises(ImmutableRosterError):
            Allocation.objects.create(
                roster=self.roster, requirement=requirement, staff=self.bilal,
                course_name='X', exam_date=date(2026, 12, 21),
                start_time=time(9, 0), end_time=time(12, 0),
                room_name='R', duration_minutes=180,
            )

    def test_audit_entries_cannot_be_edited(self):
        log = self.roster.audit_logs.first()
        log.description = 'tampered'
        with self.assertRaises(ImmutableRosterError):
            log.save()


class PublishAndRevisionTests(TestCase):
    def setUp(self):
        self.coord = make_coordinator()
        self.ali = make_staff_member('ali')
        self.bilal = make_staff_member('bilal')

    def test_publish_sets_status_time_and_log(self):
        make_requirement(required=1)
        roster = publish_roster(generate_draft_roster(self.coord), self.coord)
        roster.refresh_from_db()
        self.assertEqual(roster.status, Roster.PUBLISHED)
        self.assertIsNotNone(roster.published_at)
        self.assertTrue(
            roster.audit_logs.filter(action=AuditLog.PUBLISHED, user=self.coord).exists()
        )

    def test_empty_roster_cannot_be_published(self):
        roster = Roster.objects.create(version_number=1, created_by=self.coord)
        with self.assertRaises(RosterError):
            publish_roster(roster, self.coord)

    def test_publishing_twice_is_rejected(self):
        make_requirement(required=1)
        roster = publish_roster(generate_draft_roster(self.coord), self.coord)
        with self.assertRaises(RosterError):
            publish_roster(roster, self.coord)

    def test_revision_copies_the_published_roster_into_a_new_draft(self):
        make_requirement(required=1)
        original = publish_roster(generate_draft_roster(self.coord), self.coord)
        draft = create_revision(self.coord)
        self.assertEqual(draft.version_number, 2)
        self.assertEqual(draft.status, Roster.DRAFT)
        self.assertEqual(draft.based_on, original)
        self.assertEqual(draft.allocations.count(), 1)
        original.refresh_from_db()
        self.assertEqual(original.status, Roster.PUBLISHED)
        self.assertEqual(original.allocations.count(), 1)
        self.assertTrue(draft.audit_logs.filter(action=AuditLog.REVISION).exists())

    def test_revision_is_rejected_while_a_draft_exists(self):
        make_requirement(required=1)
        publish_roster(generate_draft_roster(self.coord), self.coord)
        create_revision(self.coord)
        with self.assertRaises(RosterError):
            create_revision(self.coord)

    def test_revision_is_rejected_without_a_published_roster(self):
        with self.assertRaises(RosterError):
            create_revision(self.coord)

    def test_editing_a_revision_leaves_the_published_version_unchanged(self):
        make_requirement(required=1)
        original = publish_roster(generate_draft_roster(self.coord), self.coord)
        draft = create_revision(self.coord)
        replace_staff(draft.allocations.get(), self.bilal, self.coord)
        self.assertEqual(original.allocations.get().staff, self.ali)
        self.assertEqual(draft.allocations.get().staff, self.bilal)
        self.assertTrue(draft.audit_logs.filter(action=AuditLog.REPLACED).exists())
        self.assertFalse(original.audit_logs.filter(action=AuditLog.REPLACED).exists())

    def test_editing_an_exam_does_not_change_a_published_roster(self):
        requirement = make_requirement(required=1)
        original = publish_roster(generate_draft_roster(self.coord), self.coord)
        ExamSession.objects.filter(pk=requirement.session_id).update(course_name='Renamed')
        self.assertEqual(original.allocations.get().course_name, 'Software Construction')

    def test_fill_vacancy_assigns_and_logs(self):
        make_requirement(required=3)
        roster = generate_draft_roster(self.coord)
        carol = make_staff_member('carol')
        fill_vacancy(roster.vacancies.get(), carol, self.coord)
        self.assertEqual(roster.allocations.count(), 3)
        self.assertEqual(roster.vacancies.count(), 0)
        self.assertTrue(roster.audit_logs.filter(action=AuditLog.ASSIGNED).exists())

    def test_fill_vacancy_rejects_unavailable_staff(self):
        make_requirement(required=3)
        roster = generate_draft_roster(self.coord)
        carol = make_staff_member('carol')
        Availability.objects.create(
            staff=carol, date=date(2026, 12, 21), start_time=time(8, 0), end_time=time(10, 0),
        )
        with self.assertRaises(RosterError) as context:
            fill_vacancy(roster.vacancies.get(), carol, self.coord)
        self.assertIn('unavailable', str(context.exception))
        self.assertEqual(roster.vacancies.count(), 1)


class RosterViewTests(TestCase):
    def setUp(self):
        self.coord = make_coordinator()
        self.ali = make_staff_member('ali')
        self.bilal = make_staff_member('bilal')
        self.client.login(username='coord', password=PASSWORD)

    def test_staff_user_is_forbidden_everywhere(self):
        make_requirement(required=1)
        roster = generate_draft_roster(self.coord)
        allocation = roster.allocations.get()
        self.client.logout()
        self.client.login(username='ali', password=PASSWORD)
        urls = [
            reverse('allocation:roster_list'),
            reverse('allocation:roster_detail', args=[roster.pk]),
            reverse('allocation:roster_publish', args=[roster.pk]),
            reverse('allocation:revise'),
            reverse('allocation:replace', args=[allocation.pk]),
            reverse('allocation:fill_vacancy', args=[1]),
            reverse('allocation:roster_export', args=[roster.pk]),
            reverse('allocation:roster_print', args=[roster.pk]),
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_roster_can_be_viewed_by_room_date_and_staff(self):
        make_requirement(required=1)
        roster = generate_draft_roster(self.coord)
        url = reverse('allocation:roster_detail', args=[roster.pk])
        for by in ('room', 'date', 'staff'):
            with self.subTest(by=by):
                response = self.client.get(url, {'by': by})
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'Software Construction')

    def test_rejected_replacement_shows_the_reason(self):
        make_requirement(course='Exam A', room_name='Room 101',
                         start=time(9, 0), end=time(12, 0), required=1)
        make_requirement(course='Exam B', room_name='Room 102',
                         start=time(11, 0), end=time(13, 0), required=1)
        roster = generate_draft_roster(self.coord)
        exam_b = roster.allocations.get(course_name='Exam B')
        response = self.client.post(
            reverse('allocation:replace', args=[exam_b.pk]),
            {'staff': self.ali.pk}, follow=True,
        )
        self.assertContains(response, 'Replacement rejected')
        exam_b.refresh_from_db()
        self.assertEqual(exam_b.staff, self.bilal)

    def test_successful_replacement_shows_a_message(self):
        make_requirement(required=1)
        roster = generate_draft_roster(self.coord)
        allocation = roster.allocations.get()
        response = self.client.post(
            reverse('allocation:replace', args=[allocation.pk]),
            {'staff': self.bilal.pk}, follow=True,
        )
        self.assertContains(response, 'replaced by')
        allocation.refresh_from_db()
        self.assertEqual(allocation.staff, self.bilal)

    def test_publish_view_publishes_the_roster(self):
        make_requirement(required=1)
        roster = generate_draft_roster(self.coord)
        response = self.client.post(reverse('allocation:roster_publish', args=[roster.pk]))
        self.assertRedirects(response, reverse('allocation:roster_detail', args=[roster.pk]))
        roster.refresh_from_db()
        self.assertEqual(roster.status, Roster.PUBLISHED)

    def test_publish_requires_post(self):
        make_requirement(required=1)
        roster = generate_draft_roster(self.coord)
        response = self.client.get(reverse('allocation:roster_publish', args=[roster.pk]))
        self.assertEqual(response.status_code, 405)

    def test_revise_view_creates_a_draft(self):
        make_requirement(required=1)
        publish_roster(generate_draft_roster(self.coord), self.coord)
        response = self.client.post(reverse('allocation:revise'))
        draft = Roster.objects.get(status=Roster.DRAFT)
        self.assertRedirects(response, reverse('allocation:roster_detail', args=[draft.pk]))

    def test_csv_export_lists_assignments_and_vacancies(self):
        make_requirement(required=3)
        roster = generate_draft_roster(self.coord)
        response = self.client.get(reverse('allocation:roster_export', args=[roster.pk]))
        self.assertEqual(response['Content-Type'], 'text/csv')
        content = response.content.decode()
        self.assertIn('Version,Status,Date,Start,End,Course,Room,Staff', content)
        self.assertIn('Ali', content)
        self.assertIn('VACANT', content)

    def test_csv_export_neutralises_spreadsheet_formulas(self):
        user = User.objects.create_user('evil', password=PASSWORD)
        Staff.objects.create(
            user=user, full_name='=HYPERLINK("http://example.com")',
            department='SE', max_duties=5,
        )
        make_requirement(required=3)
        roster = generate_draft_roster(self.coord)
        response = self.client.get(reverse('allocation:roster_export', args=[roster.pk]))
        self.assertIn("'=HYPERLINK", response.content.decode())

    def test_print_page_loads(self):
        make_requirement(required=1)
        roster = generate_draft_roster(self.coord)
        response = self.client.get(reverse('allocation:roster_print', args=[roster.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Version 1')

    def test_staff_see_only_their_own_published_duties(self):
        make_requirement(course='Exam A', room_name='Room 101',
                         start=time(9, 0), end=time(12, 0), required=1)
        make_requirement(course='Exam B', room_name='Room 102',
                         start=time(11, 0), end=time(13, 0), required=1)
        publish_roster(generate_draft_roster(self.coord), self.coord)
        self.client.logout()
        self.client.login(username='bilal', password=PASSWORD)
        response = self.client.get(reverse('accounts:staff_dashboard'))
        self.assertContains(response, 'Exam B')
        self.assertNotContains(response, 'Exam A')

    def test_staff_do_not_see_draft_duties(self):
        make_requirement(required=1)
        generate_draft_roster(self.coord)
        self.client.logout()
        self.client.login(username='ali', password=PASSWORD)
        response = self.client.get(reverse('accounts:staff_dashboard'))
        self.assertNotContains(response, 'Software Construction')

    def test_published_roster_page_is_read_only(self):
        make_requirement(required=1)
        roster = publish_roster(generate_draft_roster(self.coord), self.coord)
        response = self.client.get(reverse('allocation:roster_detail', args=[roster.pk]))
        self.assertContains(response, 'Create new version')
        self.assertNotContains(response, 'Publish roster')

    def test_version_list_shows_draft_and_published(self):
        make_requirement(required=1)
        publish_roster(generate_draft_roster(self.coord), self.coord)
        create_revision(self.coord)
        response = self.client.get(reverse('allocation:roster_list'))
        self.assertContains(response, 'Published')
        self.assertContains(response, 'Draft')