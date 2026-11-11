"""Persistent counters for the TV1 customer-login rate limiter."""
from django.db import models
from django.utils import timezone


class LoginThrottle(models.Model):
    # The SHA256 HMAC makes the key stable without storing raw IP/username pairs.
    key_hash = models.CharField(max_length=64, unique=True)
    kind = models.CharField(max_length=20)
    failures = models.PositiveIntegerField(default=0)
    window_started_at = models.DateTimeField(default=timezone.now)
    locked_until = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=['updated_at'], name='tv1_throttle_updated_idx')]

    def __str__(self):
        return f'{self.kind} | failures={self.failures}'
