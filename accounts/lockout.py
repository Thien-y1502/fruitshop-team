"""Account-wide throttling; NO global-IP lockout behind shared Azure proxies.

A username is throttled regardless of the attacker IP. A targeted attacker can
still lock an account: pair this with email-based recovery and edge-side bot
mitigation. SQL row locks are effective on PostgreSQL/MySQL; SQLite is demo-only.
"""
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from .identity import identifier_hash
from .models import LoginThrottle


def _account_key(username):
    return identifier_hash("login_account", username)


def _get_bucket(key_hash, kind, now):
    return LoginThrottle.objects.select_for_update().get_or_create(
        key_hash=key_hash,
        defaults={"kind": kind, "window_started_at": now},
    )[0]


def _increment(key_hash, kind, threshold, minutes, cooldown_minutes):
    now = timezone.now()
    with transaction.atomic():
        bucket = _get_bucket(key_hash, kind, now)
        if bucket.window_started_at <= now - timedelta(minutes=minutes):
            bucket.failures = 0
            bucket.window_started_at = now
            if not bucket.locked_until or bucket.locked_until <= now:
                bucket.locked_until = None
        bucket.failures += 1
        if bucket.failures >= threshold:
            until = now + timedelta(minutes=cooldown_minutes)
            if bucket.locked_until is None or bucket.locked_until < until:
                bucket.locked_until = until
        bucket.save()
        return bucket.locked_until is not None and bucket.locked_until > now


def _is_locked(key_hash):
    return LoginThrottle.objects.filter(
        key_hash=key_hash, locked_until__gt=timezone.now()
    ).exists()


def is_rate_limited(request, username):
    if not (username or "").strip():
        return False
    return _is_locked(_account_key(username))


def is_existing_login_identity(username):
    """Do not allocate a DB throttle row for arbitrary, unknown identifiers."""
    if not (username or "").strip():
        return False
    return get_user_model().objects.filter(
        username__iexact=username.strip(), is_active=True,
    ).exists()


def register_failure(request, username):
    if not is_existing_login_identity(username):
        return False
    return _increment(
        _account_key(username), "account",
        getattr(settings, "TV1_IDENTITY_MAX_FAILURES", 5),
        getattr(settings, "TV1_FAILURE_WINDOW_MINUTES", 15),
        getattr(settings, "TV1_LOCKOUT_MINUTES", 15),
    )


def clear_identity_failures(request, username):
    if (username or "").strip():
        LoginThrottle.objects.filter(key_hash=_account_key(username)).delete()


def is_registration_limited(username, email):
    # Independent, per-identifier counters; no shared-IP denial of service.
    return any(
        _is_locked(identifier_hash(f"registration_{kind}", value))
        for kind, value in (("username", username), ("email", email))
    )


def register_registration_attempt(username, email):
    threshold = getattr(settings, "TV1_REGISTRATION_MAX_ATTEMPTS", 3)
    window = getattr(settings, "TV1_REGISTRATION_WINDOW_MINUTES", 30)
    cooldown = getattr(settings, "TV1_REGISTRATION_LOCKOUT_MINUTES", 30)
    for kind, value in (("username", username), ("email", email)):
        _increment(identifier_hash(f"registration_{kind}", value),
                   f"signup_{kind}", threshold, window, cooldown)
