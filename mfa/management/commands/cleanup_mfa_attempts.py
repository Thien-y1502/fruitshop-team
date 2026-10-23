from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from mfa.models import AuthenticationAttempt


class Command(BaseCommand):
    help = "Remove expired admin authentication counters (schedule daily alongside clearsessions)."

    def handle(self, *args, **options):
        count, _ = AuthenticationAttempt.objects.filter(window_started__lt=timezone.now() - timedelta(minutes=15)).delete()
        self.stdout.write(f"Removed {count} expired counters.")
