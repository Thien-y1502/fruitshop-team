from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from mfa.events import record_event
from mfa.models import TOTPDevice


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
            device_id = device.pk
            device.delete()
            record_event(user, "mfa_device_revoked", object_id=device_id)
        self.stdout.write(self.style.SUCCESS("Device revoked. Enable enrollment briefly to register a replacement."))
