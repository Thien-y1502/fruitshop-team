"""Throttling and case-insensitive reservation for verified signups."""
from django.conf import settings
from django.db import models
from django.utils import timezone


class LoginThrottle(models.Model):
    key_hash = models.CharField(max_length=64, unique=True)
    kind = models.CharField(max_length=20)
    failures = models.PositiveIntegerField(default=0)
    window_started_at = models.DateTimeField(default=timezone.now)
    locked_until = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["updated_at"], name="tv1_throttle_updated_idx")]

    def __str__(self):
        return f"{self.kind} | failures={self.failures}"


class RegistrationReservation(models.Model):
    """Unique normalized identifiers across concurrent TV1 signup requests."""
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, related_name="tv1_registration_reservation",
        on_delete=models.CASCADE,
    )
    username_key = models.CharField(max_length=64, unique=True)
    email_key = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)


class RegistrationEmailOutbox(models.Model):
    """Queue verification without network timing differences on registration."""
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, related_name="tv1_verification_outbox",
        on_delete=models.CASCADE,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    last_attempt_at = models.DateTimeField(null=True, blank=True)
