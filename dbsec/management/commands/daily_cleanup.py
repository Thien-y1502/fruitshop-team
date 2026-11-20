"""DR-08: daily cleanup job (Container Apps scheduled job, runtime DB account).

Only removes expired sessions and expired throttle/enrollment rows. It never
touches audit_auditevent, django_admin_log, auth_user or orders.
"""
from django.core.management import call_command
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Run clearsessions, cleanup_mfa_attempts and cleanup_login_throttle."

    def handle(self, *args, **options):
        for name in ("clearsessions", "cleanup_mfa_attempts", "cleanup_login_throttle"):
            self.stdout.write(f"== {name}")
            call_command(name, stdout=self.stdout, stderr=self.stderr)
        self.stdout.write("Daily cleanup finished.")
