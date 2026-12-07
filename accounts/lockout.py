"""Customer login and registration throttling (SR-05, SR-06).

Limits (SR-05), each counted in a fixed window:
- ``ip``          40 failed logins per IP per 15 minutes;
- ``identity_ip`` 10 failed logins per username + IP per 15 minutes;
- ``account``     30 failed logins per username from any IP per 15 minutes;
- ``register_ip``  8 registration attempts per IP per hour.

Every attempt reserves one slot in all of its buckets *before* the password is
checked, with a conditional UPDATE, so parallel requests cannot run past a
limit and a correct password is refused once a limit is reached. A successful
login refunds only its own slots; earlier failures are kept.

Bucket keys are HMACs, so neither IPs nor usernames are stored in clear. The
client IP comes from ``core.request_ip.client_ip``. When it cannot be
determined (a trusted proxy sent no usable X-Forwarded-For), the request is
refused instead of being counted in a shared bucket that anyone could lock.
"""
from datetime import timedelta

from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.crypto import salted_hmac

from core.request_ip import client_ip

from .models import LoginThrottle

LOGIN_WINDOW = timedelta(minutes=15)
REGISTER_WINDOW = timedelta(hours=1)
IP_MAX_FAILURES = 40
IDENTITY_MAX_FAILURES = 10
ACCOUNT_MAX_FAILURES = 30
REGISTER_MAX_PER_HOUR = 8
# Longest window, used by the cleanup command.
LONGEST_WINDOW = REGISTER_WINDOW


def normalize_username(username):
    return (username or '').strip().casefold()[:150]


def _key(kind, identifier):
    return salted_hmac('accounts.throttle', f'{kind}:{identifier}', algorithm='sha256').hexdigest()


def login_buckets(ip, username):
    name = normalize_username(username)
    return [
        ('ip', _key('ip', ip), IP_MAX_FAILURES, LOGIN_WINDOW),
        ('identity_ip', _key('identity_ip', f'{ip}:{name}'), IDENTITY_MAX_FAILURES, LOGIN_WINDOW),
        ('account', _key('account', name), ACCOUNT_MAX_FAILURES, LOGIN_WINDOW),
    ]


def register_buckets(ip):
    return [('register_ip', _key('register_ip', ip), REGISTER_MAX_PER_HOUR, REGISTER_WINDOW)]


def _reserve(buckets):
    """Reserve one slot in every bucket, or none of them. Returns None when blocked."""
    now = timezone.now()
    reservations = []
    with transaction.atomic():
        for kind, key, limit, window in sorted(buckets, key=lambda b: b[1]):
            LoginThrottle.objects.get_or_create(key_hash=key, defaults={'kind': kind, 'window_started_at': now})
            LoginThrottle.objects.filter(key_hash=key, window_started_at__lte=now - window).update(
                failures=0, window_started_at=now, locked_until=None)
            reserved = LoginThrottle.objects.filter(key_hash=key, failures__lt=limit).update(
                failures=F('failures') + 1)
            if not reserved:
                transaction.set_rollback(True)
                return None
            bucket = LoginThrottle.objects.get(key_hash=key)
            if bucket.failures >= limit:
                LoginThrottle.objects.filter(pk=bucket.pk).update(locked_until=bucket.window_started_at + window)
            reservations.append((key, bucket.window_started_at))
    return tuple(reservations)


def reserve_login_attempt(request, username):
    ip = client_ip(request)
    if ip is None:
        return None
    return _reserve(login_buckets(ip, username))


def reserve_registration(request):
    ip = client_ip(request)
    if ip is None:
        return None
    return _reserve(register_buckets(ip))


def release(reservations):
    """Refund this request's own slots after a successful login."""
    for key, window_started_at in reservations or ():
        LoginThrottle.objects.filter(
            key_hash=key, window_started_at=window_started_at, failures__gt=0,
        ).update(failures=F('failures') - 1, locked_until=None)


def purge_expired(now=None):
    """Delete buckets whose window and lock have both ended. Returns the row count."""
    now = now or timezone.now()
    expired = LoginThrottle.objects.filter(window_started_at__lte=now - LONGEST_WINDOW).exclude(
        locked_until__gt=now)
    return expired.delete()[0]
