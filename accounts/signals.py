from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import UserProfile


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def create_user_profile(sender, instance, created, **kwargs):
    """Give every newly created user a profile.

    Superusers (made with `createsuperuser`) become coordinators;
    everyone else defaults to staff. The role can be changed later.
    """
    if created:
        role = UserProfile.COORDINATOR if instance.is_superuser else UserProfile.STAFF
        UserProfile.objects.get_or_create(user=instance, defaults={'role': role})