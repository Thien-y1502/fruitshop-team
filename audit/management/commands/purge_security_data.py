"""Run from a scheduled WebJob/cron, never from a public web view."""
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from django.utils import timezone

from accounts.models import LoginThrottle, RegistrationEmailOutbox, RegistrationReservation
from audit.models import AuditEvent, AuditMinuteCounter


class Command(BaseCommand):
    help = "Purge expired security logs/counters and stale unverified registrations"

    def add_arguments(self, parser):
        parser.add_argument("--audit-days", type=int, default=90)
        parser.add_argument("--throttle-days", type=int, default=2)
        parser.add_argument("--pending-days", type=int, default=7)
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--batch-size", type=int, default=500)

    def handle(self, *args, **options):
        if min(options["audit_days"], options["throttle_days"],
               options["pending_days"], options["batch_size"]) <= 0:
            raise CommandError("Retention periods and batch-size must be positive")
        now = timezone.now()
        audit_qs = AuditEvent.objects.filter(
            created_at__lt=now - timedelta(days=options["audit_days"])
        )
        throttle_qs = LoginThrottle.objects.filter(
            updated_at__lt=now - timedelta(days=options["throttle_days"])
        ).filter(Q(locked_until__isnull=True) | Q(locked_until__lte=now))
        pending_qs = RegistrationReservation.objects.filter(
            created_at__lt=now - timedelta(days=options["pending_days"]),
            user__is_active=False, user__is_staff=False, user__is_superuser=False,
        )
        aggregate_qs = AuditMinuteCounter.objects.filter(minute__lt=now - timedelta(days=options["audit_days"]))
        counts = (audit_qs.count(), aggregate_qs.count(), throttle_qs.count(), pending_qs.count())
        self.stdout.write("Expired audit/aggregate/throttle/pending: " + "/".join(map(str, counts)))
        if options["dry_run"]:
            return

        size = options["batch_size"]
        for qs, Model in ((audit_qs, AuditEvent), (aggregate_qs, AuditMinuteCounter),
                          (throttle_qs, LoginThrottle)):
            while True:
                ids = list(qs.order_by("pk").values_list("pk", flat=True)[:size])
                if not ids:
                    break
                Model.objects.filter(pk__in=ids).delete()

        # Remove stale unverified accounts (CASCADE removes reservations and
        # unsent mail); never delete activated accounts.
        while True:
            ids = list(pending_qs.order_by("pk").values_list("user_id", flat=True)[:size])
            if not ids:
                break
            RegistrationEmailOutbox.objects.filter(user_id__in=ids).delete()
            from django.contrib.auth import get_user_model
            get_user_model().objects.filter(pk__in=ids, is_active=False).delete()
        self.stdout.write("Security data cleanup completed")
