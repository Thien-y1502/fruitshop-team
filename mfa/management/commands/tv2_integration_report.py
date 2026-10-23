from importlib import import_module

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Report TV2 integration with TV1/TV3; --strict fails while any dependency is missing."

    def add_arguments(self, parser):
        parser.add_argument("--strict", action="store_true")

    def handle(self, *args, **options):
        missing = []
        for app in ("accounts", "audit", "catalog", "orders"):
            if not apps.is_installed(app):
                missing.append(f"{app}: app not installed")
        for app, module, function in (("audit", "audit.services", "record_event"),
                                      ("orders", "orders.services", "transition_order")):
            if apps.is_installed(app):
                try:
                    service = getattr(import_module(module), function)
                    if not callable(service):
                        missing.append(f"{module}.{function}: not callable")
                except (ImportError, AttributeError):
                    missing.append(f"{module}.{function}: missing")
        for item in missing:
            self.stdout.write("PENDING " + item)
        if missing and options["strict"]:
            raise CommandError("TV1/TV3 integration is incomplete; see docs/TV2_KIEM_TRA.md")
        if not missing:
            self.stdout.write(self.style.SUCCESS("TV1/TV3 dependencies found. Run full integration tests next."))
