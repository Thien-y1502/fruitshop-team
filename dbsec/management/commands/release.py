from django.core.management import call_command
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Deploy step run by the migration account: migrate, then reset runtime grants."

    def handle(self, *args, **options):
        call_command("migrate", interactive=False)
        call_command("grant_runtime_privileges")
        call_command("db_security_report")
