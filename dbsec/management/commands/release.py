from django.core.management import call_command
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Deploy step run by the migration account: migrate, seed the catalogue, reset and verify runtime grants."

    def handle(self, *args, **options):
        call_command("migrate", interactive=False)
        # Only creates missing demo categories/products; never overwrites admin changes (FR-08).
        call_command("seed_catalog")
        call_command("grant_runtime_privileges")
        # Fails the release if the runtime account has any right outside dbsec.privileges.
        call_command("db_security_report")
