from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import TestCase
from django.urls import reverse

from .models import UserProfile
from .permissions import get_role

User = get_user_model()
PASSWORD = 'Test-pass-12345'


def make_staff(username='sara'):
    return User.objects.create_user(username=username, password=PASSWORD)


def make_coordinator(username='coord'):
    user = User.objects.create_user(username=username, password=PASSWORD)
    user.profile.role = UserProfile.COORDINATOR
    user.profile.save()
    return user


class ProfileTests(TestCase):
    def test_regular_user_gets_staff_profile(self):
        user = make_staff()
        self.assertEqual(user.profile.role, UserProfile.STAFF)

    def test_superuser_gets_coordinator_profile(self):
        user = User.objects.create_superuser('boss', password=PASSWORD)
        self.assertEqual(user.profile.role, UserProfile.COORDINATOR)

    def test_password_is_hashed(self):
        user = make_staff()
        self.assertNotEqual(user.password, PASSWORD)
        self.assertIn('$', user.password)
        self.assertTrue(user.check_password(PASSWORD))

    def test_anonymous_user_has_no_role(self):
        self.assertIsNone(get_role(AnonymousUser()))


class LoginLogoutTests(TestCase):
    def test_login_page_loads(self):
        response = self.client.get(reverse('accounts:login'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'accounts/login.html')

    def test_coordinator_login_lands_on_coordinator_dashboard(self):
        make_coordinator()
        response = self.client.post(
            reverse('accounts:login'),
            {'username': 'coord', 'password': PASSWORD},
            follow=True,
        )
        self.assertTemplateUsed(response, 'accounts/coordinator_dashboard.html')

    def test_staff_login_lands_on_staff_dashboard(self):
        make_staff()
        response = self.client.post(
            reverse('accounts:login'),
            {'username': 'sara', 'password': PASSWORD},
            follow=True,
        )
        self.assertTemplateUsed(response, 'accounts/staff_dashboard.html')

    def test_wrong_password_is_rejected(self):
        make_staff()
        response = self.client.post(
            reverse('accounts:login'),
            {'username': 'sara', 'password': 'wrong-password'},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].errors)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_logout_requires_post(self):
        make_staff()
        self.client.login(username='sara', password=PASSWORD)
        response = self.client.get(reverse('accounts:logout'))
        self.assertEqual(response.status_code, 405)

    def test_logout_ends_session(self):
        make_staff()
        self.client.login(username='sara', password=PASSWORD)
        response = self.client.post(reverse('accounts:logout'))
        self.assertRedirects(response, reverse('accounts:login'))
        self.assertNotIn('_auth_user_id', self.client.session)


class AccessControlTests(TestCase):
    def test_anonymous_redirected_from_home(self):
        response = self.client.get(reverse('home'))
        self.assertRedirects(response, f"{reverse('accounts:login')}?next=/")

    def test_anonymous_redirected_from_coordinator_dashboard(self):
        url = reverse('accounts:coordinator_dashboard')
        response = self.client.get(url)
        self.assertRedirects(response, f"{reverse('accounts:login')}?next={url}")

    def test_staff_cannot_open_coordinator_dashboard(self):
        make_staff()
        self.client.login(username='sara', password=PASSWORD)
        response = self.client.get(reverse('accounts:coordinator_dashboard'))
        self.assertEqual(response.status_code, 403)

    def test_coordinator_cannot_open_staff_portal(self):
        make_coordinator()
        self.client.login(username='coord', password=PASSWORD)
        response = self.client.get(reverse('accounts:staff_dashboard'))
        self.assertEqual(response.status_code, 403)

    def test_user_without_profile_is_denied(self):
        user = make_staff()
        user.profile.delete()
        self.client.login(username='sara', password=PASSWORD)
        response = self.client.get(reverse('home'))
        self.assertEqual(response.status_code, 403)