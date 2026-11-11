"""DB-persistent IP and IP+username login throttling for the TV1 login endpoint.

For a student project, this provides restart-safe counters and demonstrates
brute-force mitigation. SQLite is for local demos; use PostgreSQL with row-level
locking and a trusted reverse proxy for multi-worker production deployment.
"""
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from audit.services import client_ip
from .models import LoginThrottle


def _buckets(request, username):
    ip = client_ip(request) or 'unknown'
    normalized = username.strip().casefold()
    configs = [
        ('ip', ip, settings.TV1_IP_MAX_FAILURES),
        ('identity_ip', f'{ip}:{normalized}', settings.TV1_IDENTITY_MAX_FAILURES),
    ]
    for kind, identifier, maximum in configs:
        yield kind, salted_hmac('tv1.throttle', f'{kind}:{identifier}').hexdigest(), maximum


def is_rate_limited(request, username):
    now = timezone.now()
    keys = [key for _, key, _ in _buckets(request, username)]
    return LoginThrottle.objects.filter(
        key_hash__in=keys, locked_until__gt=now,
    ).exists()


def register_failure(request, username):
    now = timezone.now()
    window = timedelta(minutes=settings.TV1_FAILURE_WINDOW_MINUTES)
    cooldown = timedelta(minutes=settings.TV1_LOCKOUT_MINUTES)
    hit_limit = False
    for kind, key_hash, limit in _buckets(request, username):
        with transaction.atomic():
            bucket, _ = LoginThrottle.objects.select_for_update().get_or_create(
                key_hash=key_hash,
                defaults={'kind': kind, 'window_started_at': now},
            )
            # Expired windows reset; a still-live lock is not shortened.
            if bucket.window_started_at <= now - window:
                bucket.failures = 0
                bucket.window_started_at = now
                if bucket.locked_until is None or bucket.locked_until <= now:
                    bucket.locked_until = None
            bucket.failures += 1
            if bucket.failures >= limit:
                new_expiry = now + cooldown
                if bucket.locked_until is None or bucket.locked_until < new_expiry:
                    bucket.locked_until = new_expiry
                hit_limit = True
            bucket.save()
    return hit_limit


def clear_identity_failures(request, username):
    # A successful login does NOT reset IP-wide spray protection.
    keys = [key for kind, key, _ in _buckets(request, username) if kind == 'identity_ip']
    LoginThrottle.objects.filter(key_hash__in=keys).delete()
