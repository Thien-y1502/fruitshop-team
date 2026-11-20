"""DR-08: delete login/registration counters whose window and lock have ended."""
from django.core.management.base import BaseCommand

from accounts.lockout import purge_expired


class Command(BaseCommand):
    help = "Remove expired customer login and registration counters (run daily with clearsessions)."

    def handle(self, *args, **options):
        removed = purge_expired()
        self.stdout.write(f"Removed {removed} expired login counters.")
