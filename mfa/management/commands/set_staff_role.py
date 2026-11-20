from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from mfa.events import record_event
from mfa.services import revoke_user_sessions

ROLE_PERMISSIONS = {
    "support": {"auth.view_user", "auth.change_user"},
    "inventory": {f"catalog.{action}_{model}" for action in ("view", "add", "change", "delete")
                  for model in ("category", "product")},
    "orders": {"orders.view_order", "orders.change_order", "orders.view_orderitem"},
}
ROLE_PERMISSIONS["manager"] = set().union(*ROLE_PERMISSIONS.values())


class Command(BaseCommand):
    help = "Assign a reviewed staff role by user ID; no web permission editor is exposed."

    def add_arguments(self, parser):
        parser.add_argument("user_id", type=int)
        parser.add_argument("role", choices=tuple(ROLE_PERMISSIONS))

    def handle(self, *args, **options):
        required = ROLE_PERMISSIONS[options["role"]]
        permissions = [p for p in Permission.objects.select_related("content_type")
                       if f"{p.content_type.app_label}.{p.codename}" in required]
        found = {f"{p.content_type.app_label}.{p.codename}" for p in permissions}
        if found != required:
            raise CommandError("Missing app permissions; integrate and migrate TV3 apps first: " + ", ".join(sorted(required - found)))
        with transaction.atomic():
            user = get_user_model().objects.select_for_update().filter(pk=options["user_id"]).first()
            if user is None or user.is_superuser:
                raise CommandError("Choose an existing non-superuser account")
            group, _ = Group.objects.get_or_create(name=f"TV2:{options['role']}")
            group.permissions.set(permissions)
            user.groups.set([group])
            user.user_permissions.clear()
            user.is_staff = True
            user.save(update_fields=["is_staff"])
            # A customer session opened with only a password must not survive the promotion (SR-12).
            revoke_user_sessions(user)
            record_event(None, "admin_role_assigned", "User", user.pk)
        self.stdout.write(self.style.SUCCESS(f"Staff role assigned: {options['role']} (user ID {user.pk})."))
