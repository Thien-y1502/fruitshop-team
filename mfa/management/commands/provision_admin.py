import json
import os
import secrets
import string

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import transaction

from accounts.validators import validate_username
from dbsec.crypto import encrypt_text
from mfa.events import record_event
from mfa.management.commands.set_staff_role import ROLE_PERMISSIONS
from mfa.models import TOTPDevice, TOTPEnrollmentGrant
from mfa.services import revoke_user_sessions
from mfa.totp import generate_secret, provisioning_uri

_PASSWORD_SYMBOLS = "!@#$%^&*-_=+"
_PASSWORD_ALPHABET = string.ascii_letters + string.digits + _PASSWORD_SYMBOLS


def _generate_password(length=20):
    chars = [
        secrets.choice(string.ascii_uppercase),
        secrets.choice(string.ascii_lowercase),
        secrets.choice(string.digits),
        secrets.choice(_PASSWORD_SYMBOLS),
    ]
    chars.extend(secrets.choice(_PASSWORD_ALPHABET) for _ in range(length - len(chars)))
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


class Command(BaseCommand):
    help = "Create or update a staff/superuser account and optionally provision its TOTP device."

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True)
        parser.add_argument("--email", required=True)
        parser.add_argument("--superuser", action="store_true")
        parser.add_argument("--role", choices=tuple(ROLE_PERMISSIONS))
        parser.add_argument("--generate-password", action="store_true")
        parser.add_argument("--provision-totp", action="store_true")

    def handle(self, *args, **options):
        if options["superuser"] and options["role"]:
            raise CommandError("Cannot combine --superuser with --role.")

        username = (options["username"] or "").strip()
        try:
            validate_username(username)
        except ValidationError as exc:
            raise CommandError("; ".join(exc.messages)) from exc

        email = (options["email"] or "").strip()
        if len(email) > 254:
            raise CommandError("Email exceeds maximum length of 254 characters.")
        try:
            validate_email(email)
        except ValidationError as exc:
            raise CommandError("; ".join(exc.messages)) from exc

        role = options["role"]
        permissions = []
        if role:
            required = ROLE_PERMISSIONS[role]
            permissions = [
                perm
                for perm in Permission.objects.select_related("content_type")
                if f"{perm.content_type.app_label}.{perm.codename}" in required
            ]
            found = {f"{perm.content_type.app_label}.{perm.codename}" for perm in permissions}
            if found != required:
                raise CommandError(
                    "Missing app permissions; integrate and migrate TV3 apps first: "
                    + ", ".join(sorted(required - found))
                )

        user_model = get_user_model()
        with transaction.atomic():
            existing = user_model.objects.select_for_update().filter(username__iexact=username).first()
            if existing is not None and existing.username != username:
                raise CommandError("An account with this username (different case) already exists.")

            email_qs = user_model.objects.filter(email__iexact=email)
            if existing is not None:
                email_qs = email_qs.exclude(pk=existing.pk)
            if email_qs.exists():
                raise CommandError("Email is already assigned to another account.")

            generated_password = None
            raw_password = None
            if options["generate_password"]:
                generated_password = _generate_password()
                raw_password = generated_password
            elif os.environ.get("PROVISION_ADMIN_PASSWORD"):
                raw_password = os.environ["PROVISION_ADMIN_PASSWORD"]
            elif existing is None:
                raise CommandError(
                    "Set PROVISION_ADMIN_PASSWORD or pass --generate-password when creating an account."
                )

            if raw_password is not None:
                target = existing or user_model(username=username, email=email)
                try:
                    validate_password(raw_password, user=target)
                except ValidationError as exc:
                    raise CommandError("; ".join(exc.messages)) from exc

            created = existing is None
            if created:
                user = user_model(
                    username=username,
                    email=email,
                    is_staff=True,
                    is_superuser=bool(options["superuser"]),
                    is_active=True,
                )
                user.set_password(raw_password)
                user.save()
            else:
                user = existing
                user.email = email
                user.is_staff = True
                user.is_superuser = bool(options["superuser"])
                user.is_active = True
                update_fields = ["email", "is_staff", "is_superuser", "is_active"]
                if raw_password is not None:
                    user.set_password(raw_password)
                    update_fields.append("password")
                user.save(update_fields=update_fields)
                # SR-12: invalidate any existing sessions whenever a staff account is updated.
                revoke_user_sessions(user)

            if role:
                group, _ = Group.objects.get_or_create(name=f"TV2:{role}")
                group.permissions.set(permissions)
                user.groups.set([group])
                user.user_permissions.clear()

            totp_secret = None
            uri = None
            device = None
            if options["provision_totp"]:
                totp_secret = generate_secret()
                encrypted_secret = encrypt_text(totp_secret)
                device, _ = TOTPDevice.objects.update_or_create(
                    user=user,
                    defaults={
                        "encrypted_secret": encrypted_secret,
                        "last_step": -1,
                        "is_active": True,
                    },
                )
                TOTPEnrollmentGrant.objects.filter(user=user).delete()
                uri = provisioning_uri(totp_secret, user.username)

            record_event(
                None,
                "admin_user_added" if created else "admin_user_changed",
                "User",
                user.pk,
            )
            if device is not None:
                record_event(None, "mfa_enrollment_success", "TOTPDevice", device.pk)

        payload = {
            "username": user.username,
            "email": user.email,
        }
        if generated_password is not None:
            payload["password"] = generated_password
        if totp_secret is not None:
            payload["totp_secret"] = totp_secret
            payload["provisioning_uri"] = uri
        self.stdout.write(json.dumps(payload, ensure_ascii=False))
