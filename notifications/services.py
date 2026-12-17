import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction

from .models import Notification

logger = logging.getLogger(__name__)


def user_group(user_id):
    """The channel group of one user. Built on the server, never from browser input."""
    return f'notifications_user_{user_id}'


def push_notification(notification):
    """Send a saved notification to the user's open WebSocket(s), after the commit."""
    layer = get_channel_layer()
    if layer is None:
        return
    group = user_group(notification.user_id)
    event = {
        'type': 'notification.message',  # handled by NotificationConsumer.notification_message
        'id': notification.pk,
        'message': notification.message,
        'created': notification.created_at.isoformat(),
    }

    def send():
        try:
            async_to_sync(layer.group_send)(group, event)
        except Exception:  # the notification is saved either way
            logger.exception('Could not push notification %s', notification.pk)

    transaction.on_commit(send)


def _describe(allocation):
    return (f'{allocation.course_name}, {allocation.room_name}, {allocation.exam_date:%d %b} '
            f'{allocation.start_time:%H:%M}-{allocation.end_time:%H:%M}')


def _ordered(duties):
    return sorted(duties, key=lambda a: (a.exam_date, a.start_time, a.room_name))


def _duties_by_staff(roster):
    result = {}
    for allocation in roster.allocations.select_related('staff__user'):
        entry = result.setdefault(allocation.staff_id, {'staff': allocation.staff, 'duties': {}})
        entry['duties'][allocation.requirement_id] = allocation
    return result


def _build_message(roster, revised, total, added, removed):
    if not revised:
        return (f'Roster v{roster.version_number} has been published. '
                f'You have {total} duty(ies); see My Duties.')
    parts = [f'Roster v{roster.version_number} revised your duties.']
    if added:
        parts.append('Added: ' + '; '.join(_describe(a) for a in _ordered(added)) + '.')
    if removed:
        parts.append('Removed: ' + '; '.join(_describe(a) for a in _ordered(removed)) + '.')
    parts.append(f'You now have {total} duty(ies).')
    return ' '.join(parts)


def notify_roster_published(roster):
    """Notify only the staff whose duties are new or changed. Returns how many were notified."""
    previous = roster.based_on  # the published version this one replaces, if any
    new = _duties_by_staff(roster)
    old = _duties_by_staff(previous) if previous else {}

    notified = 0
    for staff_id in set(new) | set(old):
        new_entry = new.get(staff_id)
        old_entry = old.get(staff_id)
        new_duties = new_entry['duties'] if new_entry else {}
        old_duties = old_entry['duties'] if old_entry else {}
        added = [d for key, d in new_duties.items() if key not in old_duties]
        removed = [d for key, d in old_duties.items() if key not in new_duties]
        if previous and not added and not removed:
            continue  # nothing changed for this person
        staff = (new_entry or old_entry)['staff']
        notification = Notification.objects.create(
            user=staff.user,
            roster=roster,
            message=_build_message(roster, previous is not None, len(new_duties), added, removed),
        )
        push_notification(notification)
        notified += 1
    return notified