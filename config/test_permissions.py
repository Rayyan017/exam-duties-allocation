from datetime import date, time

from django.test import TestCase
from django.urls import reverse

from allocation.services import generate_draft_roster
from allocation.tests import PASSWORD, make_coordinator, make_requirement, make_staff_member
from staff.models import Availability


class PermissionMatrixTests(TestCase):
    def setUp(self):
        self.coord = make_coordinator()
        self.member = make_staff_member('sara')
        self.requirement = make_requirement(required=2)
        self.window = Availability.objects.create(
            staff=self.member, date=date(2026, 12, 21),
            start_time=time(8, 0), end_time=time(9, 0),
        )
        self.roster = generate_draft_roster(self.coord)
        self.allocation = self.roster.allocations.first()
        self.vacancy = self.roster.vacancies.first()

    def get_urls(self):
        req, roster = self.requirement, self.roster.pk
        return [
            ('accounts:coordinator_dashboard', []),
            ('staff:list', []), ('staff:create', []),
            ('staff:detail', [self.member.pk]), ('staff:edit', [self.member.pk]),
            ('exams:room_list', []), ('exams:room_edit', [req.room_id]),
            ('exams:exam_list', []), ('exams:exam_create', []),
            ('exams:exam_detail', [req.session_id]), ('exams:exam_edit', [req.session_id]),
            ('exams:requirement_edit', [req.pk]),
            ('allocation:dashboard', []), ('allocation:roster_list', []),
            ('allocation:roster_detail', [roster]), ('allocation:roster_export', [roster]),
            ('allocation:roster_print', [roster]),
        ]

    def post_urls(self):
        """Actions that change data. Ordered so the destructive ones come last."""
        req, roster = self.requirement, self.roster.pk
        return [
            ('staff:toggle_active', [self.member.pk]),
            ('staff:availability_delete', [self.window.pk]),
            ('allocation:replace', [self.allocation.pk]),
            ('allocation:fill_vacancy', [self.vacancy.pk]),
            ('allocation:roster_publish', [roster]),
            ('allocation:revise', []),
            ('allocation:generate', []),
            ('allocation:discard', []),
            ('exams:requirement_delete', [req.pk]),
            ('exams:exam_delete', [req.session_id]),
            ('exams:room_delete', [req.room_id]),
        ]

    def all_urls(self):
        return self.get_urls() + self.post_urls()

    def test_anonymous_user_is_redirected_to_login_everywhere(self):
        for name, args in self.all_urls():
            with self.subTest(url=name):
                url = reverse(name, args=args)
                response = self.client.get(url)
                self.assertRedirects(
                    response, f"{reverse('accounts:login')}?next={url}",
                    fetch_redirect_response=False,
                )

    def test_staff_member_is_forbidden_from_every_coordinator_url(self):
        self.client.login(username='sara', password=PASSWORD)
        for name, args in self.all_urls():
            with self.subTest(url=name):
                self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 403)

    def test_coordinator_can_reach_every_coordinator_url(self):
        self.client.login(username='coord', password=PASSWORD)
        for name, args in self.get_urls():
            with self.subTest(url=name):
                self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200)
        for name, args in self.post_urls():
            with self.subTest(url=name):
                response = self.client.post(reverse(name, args=args))
                # 404 is allowed: an earlier action may have removed the object.
                self.assertIn(response.status_code, (200, 302, 404))
                self.assertNotIn('/accounts/login/', response.get('Location', ''))

    def test_coordinator_is_forbidden_from_staff_only_urls(self):
        self.client.login(username='coord', password=PASSWORD)
        for name in ('accounts:staff_dashboard', 'notifications:mark_all_read'):
            with self.subTest(url=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403)

    def test_staff_member_can_reach_the_staff_dashboard(self):
        self.client.login(username='sara', password=PASSWORD)
        self.assertEqual(self.client.get(reverse('accounts:staff_dashboard')).status_code, 200)

    def test_error_pages_do_not_leak_internal_details(self):
        self.client.login(username='coord', password=PASSWORD)
        missing = self.client.get(reverse('staff:detail', args=[99999]))
        self.assertEqual(missing.status_code, 404)
        self.client.logout()
        self.client.login(username='sara', password=PASSWORD)
        forbidden = self.client.get(reverse('staff:list'))
        for response in (missing, forbidden):
            content = response.content.decode()
            self.assertNotIn('Traceback', content)
            self.assertNotIn('DoesNotExist', content)