from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from mfa.events import record_event
from mfa.models import TOTPDevice, TOTPEnrollmentGrant
from mfa.services import revoke_user_sessions


class Command(BaseCommand):
    help = "Deactivate a staff or superuser account, revoke its TOTP device, and end its sessions."

    def add_arguments(self, parser):
        parser.add_argument("user_id", nargs="?", type=int)
        parser.add_argument("--username")

    def handle(self, *args, **options):
        user_id = options["user_id"]
        has_username = options["username"] is not None
        if (user_id is None and not has_username) or (user_id is not None and has_username):
            raise CommandError("Specify either user_id or --username, not both.")

        username = (options["username"] or "").strip()
        if has_username and not username:
            raise CommandError("Username must not be empty.")

        user_model = get_user_model()
        with transaction.atomic():
            if user_id is not None:
                user = user_model.objects.select_for_update().filter(pk=user_id).first()
            else:
                user = user_model.objects.select_for_update().filter(username=username).first()

            if user is None:
                raise CommandError("Staff account not found.")
            if not user.is_staff and not user.is_superuser:
                raise CommandError("Target account is not a staff or superuser account.")

            user.is_active = False
            user.save(update_fields=["is_active"])
            deleted_devices, _ = TOTPDevice.objects.filter(user=user).delete()
            TOTPEnrollmentGrant.objects.filter(user=user).delete()
            revoke_user_sessions(user)

            if deleted_devices > 0:
                record_event(None, "mfa_device_revoked", "User", user.pk)
            record_event(None, "admin_user_changed", "User", user.pk)

        self.stdout.write(self.style.SUCCESS(f"Staff account deactivated (user ID {user.pk})."))
