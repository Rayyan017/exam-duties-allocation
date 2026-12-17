from asgiref.sync import sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from allocation.models import AuditLog
from allocation.services import (
    create_revision, generate_draft_roster, publish_roster, replace_staff,
)
from allocation.tests import PASSWORD, make_coordinator, make_requirement, make_staff_member

from .models import Notification
from .routing import websocket_urlpatterns

User = get_user_model()

# The consumers without the session middleware, so tests can set the user directly.
application = URLRouter(websocket_urlpatterns)


def build_revision(coord):
    """v1 is published with Ali on the exam; v2 is a draft where Bilal replaces Ali.

    Carol has no duties in either version.
    """
    ali = make_staff_member('ali')
    bilal = make_staff_member('bilal')
    carol = make_staff_member('carol')
    make_requirement(required=1)
    original = publish_roster(generate_draft_roster(coord), coord)
    draft = create_revision(coord)
    replace_staff(draft.allocations.get(), bilal, coord)
    return ali, bilal, carol, original, draft


class NotificationLogicTests(TestCase):
    def setUp(self):
        self.coord = make_coordinator()

    def test_first_publish_notifies_only_staff_with_duties(self):
        ali = make_staff_member('ali')
        bilal = make_staff_member('bilal')
        make_requirement(required=1)
        publish_roster(generate_draft_roster(self.coord), self.coord)
        self.assertEqual(Notification.objects.filter(user=ali.user).count(), 1)
        self.assertEqual(Notification.objects.filter(user=bilal.user).count(), 0)
        self.assertIn('published', Notification.objects.get(user=ali.user).message)

    def test_revision_notifies_added_and_removed_staff_only(self):
        ali, bilal, carol, original, draft = build_revision(self.coord)
        publish_roster(draft, self.coord)
        newest_for_ali = Notification.objects.filter(user=ali.user).first()
        self.assertIn('Removed', newest_for_ali.message)
        self.assertIn('Added', Notification.objects.get(user=bilal.user).message)
        self.assertEqual(Notification.objects.filter(user=carol.user).count(), 0)

    def test_unchanged_revision_notifies_nobody(self):
        make_staff_member('ali')
        make_requirement(required=1)
        publish_roster(generate_draft_roster(self.coord), self.coord)
        before = Notification.objects.count()
        publish_roster(create_revision(self.coord), self.coord)
        self.assertEqual(Notification.objects.count(), before)

    def test_notification_points_to_the_published_roster(self):
        ali, bilal, carol, original, draft = build_revision(self.coord)
        publish_roster(draft, self.coord)
        self.assertEqual(Notification.objects.get(user=bilal.user).roster, draft)

    def test_publish_log_counts_notified_staff(self):
        ali, bilal, carol, original, draft = build_revision(self.coord)
        publish_roster(draft, self.coord)
        log = draft.audit_logs.get(action=AuditLog.PUBLISHED)
        self.assertIn('2 staff notified', log.description)


class NotificationViewTests(TestCase):
    def setUp(self):
        self.coord = make_coordinator()

    def test_mark_all_read_only_affects_own_notifications(self):
        ali, bilal, carol, original, draft = build_revision(self.coord)
        publish_roster(draft, self.coord)
        self.client.login(username='ali', password=PASSWORD)
        response = self.client.post(reverse('notifications:mark_all_read'))
        self.assertRedirects(response, reverse('accounts:staff_dashboard'))
        self.assertFalse(Notification.objects.filter(user=ali.user, is_read=False).exists())
        self.assertTrue(Notification.objects.filter(user=bilal.user, is_read=False).exists())

    def test_mark_all_read_requires_post_and_staff_role(self):
        make_staff_member('ali')
        self.client.login(username='ali', password=PASSWORD)
        self.assertEqual(self.client.get(reverse('notifications:mark_all_read')).status_code, 405)
        self.client.logout()
        self.client.login(username='coord', password=PASSWORD)
        self.assertEqual(self.client.get(reverse('notifications:mark_all_read')).status_code, 403)

    def test_dashboard_shows_only_own_notifications(self):
        ali, bilal, carol, original, draft = build_revision(self.coord)
        publish_roster(draft, self.coord)
        self.client.login(username='bilal', password=PASSWORD)
        response = self.client.get(reverse('accounts:staff_dashboard'))
        owners = {n.user_id for n in response.context['notifications']}
        self.assertEqual(owners, {bilal.user.pk})

    def test_dashboard_counts_unread_notifications(self):
        ali, bilal, carol, original, draft = build_revision(self.coord)
        publish_roster(draft, self.coord)
        self.client.login(username='ali', password=PASSWORD)
        response = self.client.get(reverse('accounts:staff_dashboard'))
        self.assertEqual(response.context['unread_count'], 2)  # v1 published + v2 removed


class WebSocketTests(TransactionTestCase):
    """TransactionTestCase, because the push happens after the database commit."""

    def make_communicator(self, user):
        communicator = WebsocketCommunicator(application, '/ws/notifications/')
        communicator.scope['user'] = user
        return communicator

    async def test_anonymous_connection_is_rejected(self):
        communicator = self.make_communicator(AnonymousUser())
        connected, _ = await communicator.connect()
        self.assertFalse(connected)

    async def test_logged_in_user_can_connect(self):
        user = await sync_to_async(User.objects.create_user)('sara', password=PASSWORD)
        communicator = self.make_communicator(user)
        connected, _ = await communicator.connect()
        self.assertTrue(connected)
        self.assertTrue(await communicator.receive_nothing())
        await communicator.disconnect()

    async def test_only_affected_staff_receive_live_notifications(self):
        coord = await sync_to_async(make_coordinator)()
        ali, bilal, carol, original, draft = await sync_to_async(build_revision)(coord)
        communicators = {
            'ali': self.make_communicator(ali.user),
            'bilal': self.make_communicator(bilal.user),
            'carol': self.make_communicator(carol.user),
        }
        for communicator in communicators.values():
            connected, _ = await communicator.connect()
            self.assertTrue(connected)

        await sync_to_async(publish_roster)(draft, coord)

        bilal_message = await communicators['bilal'].receive_json_from(timeout=3)
        ali_message = await communicators['ali'].receive_json_from(timeout=3)
        self.assertIn('Added', bilal_message['message'])
        self.assertIn('Removed', ali_message['message'])
        self.assertNotIn('Removed', bilal_message['message'])
        self.assertTrue(await communicators['carol'].receive_nothing(timeout=0.5))

        for communicator in communicators.values():
            await communicator.disconnect()