from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from mfa.models import AuthenticationAttempt, TOTPEnrollmentGrant


class Command(BaseCommand):
    help = "Remove expired admin authentication counters and enrollment grants (schedule daily alongside clearsessions)."

    def handle(self, *args, **options):
        now = timezone.now()
        count, _ = AuthenticationAttempt.objects.filter(window_started__lt=now - timedelta(minutes=15)).delete()
        grants, _ = TOTPEnrollmentGrant.objects.filter(expires_at__lte=now).delete()
        self.stdout.write(f"Removed {count} expired counters and {grants} expired enrollment grants.")
