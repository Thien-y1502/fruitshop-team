"""Deactivate temporary customer accounts created by the staging DAST run (QA-05).

Accounts are never deleted (the runtime account has no DELETE on auth_user):
they are set inactive and their sessions are removed. Staff accounts and names
that do not start with the prefix are never touched.
"""
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.validators import validate_username


class Command(BaseCommand):
    help = "Set inactive every non-staff account whose name starts with --prefix, and end its sessions."

    def add_arguments(self, parser):
        parser.add_argument("--prefix", required=True, help="for example dast_")

    def handle(self, *args, prefix, **options):
        if len(prefix) < 4 or not prefix.endswith("_"):
            raise CommandError("prefix must be at least 4 characters and end with '_'")
        validate_username(prefix + "x")
        users = get_user_model().objects.filter(
            username__startswith=prefix, is_staff=False, is_superuser=False,
        )
        with transaction.atomic():
            ids = {str(pk) for pk in users.values_list("pk", flat=True)}
            changed = users.filter(is_active=True).update(is_active=False)
            ended = 0
            for session in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
                if session.get_decoded().get("_auth_user_id") in ids:
                    session.delete()
                    ended += 1
        self.stdout.write(f"Deactivated {changed} accounts, ended {ended} sessions (matched {len(ids)}).")
