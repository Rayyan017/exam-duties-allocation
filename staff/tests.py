from datetime import date, time

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from accounts.models import UserProfile

from .models import Availability, Staff

User = get_user_model()
PASSWORD = 'Test-pass-12345'
NEW_PASSWORD = 'Sturdy-pass-98765'


def make_coordinator():
    user = User.objects.create_user('coord', password=PASSWORD)
    user.profile.role = UserProfile.COORDINATOR
    user.profile.save()
    return user


def make_staff_member(username='sara', full_name='Sara Khan', **extra):
    user = User.objects.create_user(username, password=PASSWORD)
    return Staff.objects.create(
        user=user, full_name=full_name, department='Software Engineering',
        max_duties=5, **extra,
    )


def staff_form_data(**overrides):
    data = {
        'username': 'ali',
        'password': NEW_PASSWORD,
        'full_name': 'Ali Raza',
        'department': 'Software Engineering',
        'max_duties': '4',
        'max_duties_per_day': '2',
        'is_active': 'on',
    }
    data.update(overrides)
    return data


class StaffModelTests(TestCase):
    def test_availability_end_must_be_after_start(self):
        member = make_staff_member()
        window = Availability(
            staff=member, date=date(2026, 12, 20),
            start_time=time(10, 0), end_time=time(9, 0),
        )
        with self.assertRaises(ValidationError):
            window.full_clean()

    def test_database_rejects_end_before_start(self):
        member = make_staff_member()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Availability.objects.create(
                staff=member, date=date(2026, 12, 20),
                start_time=time(10, 0), end_time=time(10, 0),
            )

    def test_per_day_limit_of_zero_is_invalid(self):
        user = User.objects.create_user('zero', password=PASSWORD)
        member = Staff(
            user=user, full_name='Zero', department='SE',
            max_duties=3, max_duties_per_day=0,
        )
        with self.assertRaises(ValidationError):
            member.full_clean()


class StaffAccessTests(TestCase):
    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get(reverse('staff:list'))
        self.assertRedirects(
            response, f"{reverse('accounts:login')}?next={reverse('staff:list')}"
        )

    def test_staff_user_is_forbidden_everywhere(self):
        make_staff_member('sara')
        target = make_staff_member('target', 'Target Person')
        window = Availability.objects.create(
            staff=target, date=date(2026, 12, 20),
            start_time=time(9, 0), end_time=time(12, 0),
        )
        self.client.login(username='sara', password=PASSWORD)
        urls = [
            reverse('staff:list'),
            reverse('staff:create'),
            reverse('staff:detail', args=[target.pk]),
            reverse('staff:edit', args=[target.pk]),
            reverse('staff:toggle_active', args=[target.pk]),
            reverse('staff:availability_delete', args=[window.pk]),
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)


class StaffCrudTests(TestCase):
    def setUp(self):
        make_coordinator()
        self.client.login(username='coord', password=PASSWORD)

    def test_list_page_shows_staff(self):
        make_staff_member('sara', 'Sara Khan')
        response = self.client.get(reverse('staff:list'))
        self.assertContains(response, 'Sara Khan')

    def test_create_staff_creates_login_and_record(self):
        response = self.client.post(reverse('staff:create'), staff_form_data())
        member = Staff.objects.get(user__username='ali')
        self.assertRedirects(response, reverse('staff:detail', args=[member.pk]))
        self.assertEqual(member.max_duties, 4)
        self.assertEqual(member.max_duties_per_day, 2)
        self.assertEqual(member.user.profile.role, UserProfile.STAFF)
        self.assertNotEqual(member.user.password, NEW_PASSWORD)
        self.assertTrue(member.user.check_password(NEW_PASSWORD))

    def test_duplicate_username_is_rejected(self):
        make_staff_member('ali', 'Existing Ali')
        response = self.client.post(reverse('staff:create'), staff_form_data())
        self.assertEqual(response.status_code, 200)
        self.assertIn('username', response.context['form'].errors)
        self.assertEqual(Staff.objects.count(), 1)

    def test_weak_password_is_rejected(self):
        response = self.client.post(
            reverse('staff:create'), staff_form_data(password='123')
        )
        self.assertIn('password', response.context['form'].errors)
        self.assertFalse(User.objects.filter(username='ali').exists())

    def test_negative_max_duties_is_rejected(self):
        response = self.client.post(
            reverse('staff:create'), staff_form_data(max_duties='-1')
        )
        self.assertIn('max_duties', response.context['form'].errors)
        self.assertEqual(Staff.objects.count(), 0)

    def test_zero_per_day_limit_is_rejected(self):
        response = self.client.post(
            reverse('staff:create'), staff_form_data(max_duties_per_day='0')
        )
        self.assertIn('max_duties_per_day', response.context['form'].errors)
        self.assertEqual(Staff.objects.count(), 0)

    def test_edit_updates_limits(self):
        member = make_staff_member()
        self.client.post(reverse('staff:edit', args=[member.pk]), {
            'full_name': 'Sara Khan',
            'department': 'Software Engineering',
            'max_duties': '8',
            'max_duties_per_day': '',
            'is_active': 'on',
        })
        member.refresh_from_db()
        self.assertEqual(member.max_duties, 8)
        self.assertIsNone(member.max_duties_per_day)

    def test_toggle_active_flips_status(self):
        member = make_staff_member()
        self.client.post(reverse('staff:toggle_active', args=[member.pk]))
        member.refresh_from_db()
        self.assertFalse(member.is_active)
        self.client.post(reverse('staff:toggle_active', args=[member.pk]))
        member.refresh_from_db()
        self.assertTrue(member.is_active)

    def test_toggle_requires_post(self):
        member = make_staff_member()
        response = self.client.get(reverse('staff:toggle_active', args=[member.pk]))
        self.assertEqual(response.status_code, 405)


class AvailabilityTests(TestCase):
    def setUp(self):
        make_coordinator()
        self.client.login(username='coord', password=PASSWORD)
        self.member = make_staff_member()
        self.url = reverse('staff:detail', args=[self.member.pk])

    def test_add_availability(self):
        response = self.client.post(self.url, {
            'date': '2026-12-20', 'start_time': '09:00',
            'end_time': '12:00', 'reason': 'Conference',
        })
        self.assertRedirects(response, self.url)
        window = self.member.unavailability.get()
        self.assertEqual(window.start_time, time(9, 0))
        self.assertEqual(window.end_time, time(12, 0))

    def test_end_before_start_is_rejected(self):
        response = self.client.post(self.url, {
            'date': '2026-12-20', 'start_time': '12:00', 'end_time': '09:00',
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].errors)
        self.assertEqual(self.member.unavailability.count(), 0)

    def test_end_equal_to_start_is_rejected(self):
        response = self.client.post(self.url, {
            'date': '2026-12-20', 'start_time': '09:00', 'end_time': '09:00',
        })
        self.assertTrue(response.context['form'].errors)
        self.assertEqual(self.member.unavailability.count(), 0)

    def test_all_day_fills_the_whole_day(self):
        self.client.post(self.url, {'date': '2026-12-20', 'all_day': 'on'})
        window = self.member.unavailability.get()
        self.assertEqual(window.start_time, time(0, 0))
        self.assertEqual(window.end_time, time(23, 59, 59))

    def test_times_required_without_all_day(self):
        response = self.client.post(self.url, {'date': '2026-12-20'})
        self.assertIn('start_time', response.context['form'].errors)
        self.assertIn('end_time', response.context['form'].errors)
        self.assertEqual(self.member.unavailability.count(), 0)

    def test_delete_availability(self):
        window = Availability.objects.create(
            staff=self.member, date=date(2026, 12, 20),
            start_time=time(9, 0), end_time=time(12, 0),
        )
        response = self.client.post(
            reverse('staff:availability_delete', args=[window.pk])
        )
        self.assertRedirects(response, self.url)
        self.assertEqual(self.member.unavailability.count(), 0)