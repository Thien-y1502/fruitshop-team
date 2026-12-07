from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from mfa.events import record_event
from mfa.models import TOTPDevice, TOTPEnrollmentGrant
from mfa.services import revoke_user_sessions


class Command(BaseCommand):
    help = "Revoke a lost TOTP device by user ID; existing MFA sessions become invalid immediately."

    def add_arguments(self, parser):
        parser.add_argument("user_id", type=int)

    def handle(self, *args, **options):
        with transaction.atomic():
            user = get_user_model().objects.select_for_update().filter(pk=options["user_id"], is_staff=True).first()
            if user is None:
                raise CommandError("Staff account not found")
            device = TOTPDevice.objects.filter(user=user).first()
            if device is None:
                raise CommandError("No TOTP device to revoke")
            device.delete()
            TOTPEnrollmentGrant.objects.filter(user=user).delete()
            revoke_user_sessions(user)
            record_event(None, "mfa_device_revoked", "User", user.pk)
        self.stdout.write(self.style.SUCCESS(
            "Device revoked. Run authorize_admin_mfa for this user and enable enrollment briefly to register a replacement."))
