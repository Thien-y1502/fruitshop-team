"""Scheduled outbox worker, e.g. Azure WebJob/cron every minute."""
from datetime import timedelta
from urllib.parse import urljoin

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django.db.models import Q

from accounts.models import RegistrationEmailOutbox


class Command(BaseCommand):
    help = "Send queued activation links without disclosing signup existence in HTTP"

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)

    def handle(self, *args, **options):
        base = getattr(settings, "TV1_PUBLIC_BASE_URL", "").strip().rstrip("/")
        if not base:
            raise CommandError("Set TV1_PUBLIC_BASE_URL before sending activation emails")
        if not settings.DEBUG and not base.startswith("https://"):
            raise CommandError("Production activation URL must use HTTPS")
        if not settings.DEBUG and not getattr(settings, "TV1_VERIFICATION_EMAIL_READY", False):
            raise CommandError("Production email delivery must be explicitly configured")
        if options["limit"] <= 0:
            raise CommandError("--limit must be positive")

        now = timezone.now()
        queue = RegistrationEmailOutbox.objects.select_related("user").filter(
            sent_at__isnull=True, attempts__lt=5,
        ).filter(
            Q(last_attempt_at__isnull=True) |
            Q(last_attempt_at__lt=now - timedelta(minutes=10))
        ).order_by("created_at")[:options["limit"]]
        successes = 0
        for task in list(queue):
            if (task.user.is_active or task.user.is_staff or task.user.is_superuser
                    or not hasattr(task.user, "tv1_registration_reservation")):
                task.delete()
                continue
            # Store no raw token in the database: create a fresh one at send time.
            token = default_token_generator.make_token(task.user)
            uid = urlsafe_base64_encode(force_bytes(task.user.pk))
            route = reverse("accounts:activate", args=[uid, token])
            link = urljoin(base + "/", route.lstrip("/"))
            task.attempts += 1
            task.last_attempt_at = timezone.now()
            task.save(update_fields=["attempts", "last_attempt_at"])
            try:
                send_mail(
                    "Xác minh tài khoản FruitShop",
                    "Mở liên kết để xác minh tài khoản: " + link,
                    settings.DEFAULT_FROM_EMAIL,
                    [task.user.email],
                    fail_silently=False,
                )
            except Exception:  # The backend may have many different errors.
                # Never log the email address, activation token or exception body.
                self.stderr.write("verification_email_delivery_failed")
            else:
                task.sent_at = timezone.now()
                task.save(update_fields=["sent_at"])
                successes += 1
        self.stdout.write(f"Verification messages sent: {successes}")
