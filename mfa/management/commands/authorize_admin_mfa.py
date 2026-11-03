import secrets
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from mfa.enrollment import token_digest
from mfa.events import record_event
from mfa.models import TOTPDevice, TOTPEnrollmentGrant


class Command(BaseCommand):
    help = "Issue a single-use TOTP enrollment code for one staff user (valid 10 minutes)."

    def add_arguments(self, parser):
        parser.add_argument("user_id", type=int)

    def handle(self, *args, **options):
        with transaction.atomic():
            user = get_user_model().objects.select_for_update().filter(
                pk=options["user_id"], is_staff=True, is_active=True).first()
            if user is None:
                raise CommandError("Active staff account not found")
            if TOTPDevice.objects.filter(user=user).exists():
                raise CommandError("Revoke the existing device before authorizing replacement")
            token = secrets.token_urlsafe(32)
            TOTPEnrollmentGrant.objects.update_or_create(user=user, defaults={
                "token_digest": token_digest(token), "auth_hash": user.get_session_auth_hash(),
                "expires_at": timezone.now() + timedelta(minutes=10),
            })
            record_event(user, "mfa_enrollment_authorized", "User", user.pk)
        # Deliver privately after checking the owner's identity, never in a URL/log.
        self.stdout.write(token)
