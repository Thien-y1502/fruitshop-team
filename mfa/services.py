import hashlib
import hmac
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from dbsec.crypto import DecryptionError, decrypt_text

from .models import AuthenticationAttempt, TOTPDevice
from .totp import matching_step

MFA_SESSION_KEY = "admin_mfa"
PENDING_SESSION_KEY = "admin_mfa_enrollment"
WINDOW = timedelta(minutes=15)


def bucket_key(value):
    return hmac.new(settings.SECRET_KEY.encode(), ("admin-mfa:" + value).encode(), hashlib.sha256).hexdigest()


def _reserve_buckets(buckets):
    """Reserve in-flight checks; failed checks retain their slot until expiry."""
    now = timezone.now()
    reservations = []
    with transaction.atomic():
        for name, limit in buckets:
            key = bucket_key(name)
            AuthenticationAttempt.objects.get_or_create(key=key, defaults={"window_started": now})
            AuthenticationAttempt.objects.filter(key=key, window_started__lte=now - WINDOW).update(
                attempts=0, window_started=now)
            if not AuthenticationAttempt.objects.filter(key=key, attempts__lt=limit).update(attempts=F("attempts") + 1):
                transaction.set_rollback(True)
                return None
            window = AuthenticationAttempt.objects.values_list("window_started", flat=True).get(key=key)
            reservations.append((key, window))
    return tuple(reservations)


def reserve_attempts(username, remote_addr):
    if not remote_addr:
        return None
    name = username.strip().casefold()
    return _reserve_buckets([
        ("ip:" + remote_addr, 40),
        ("identity-ip:" + remote_addr + ":" + name, 5),
        # SR-05/SR-11: limit per account from every IP, so rotating IPs does not help.
        ("account:" + name, 30),
    ])


def revoke_user_sessions(user):
    """End every session of ``user`` (role change, device revocation)."""
    from django.contrib.sessions.models import Session

    target = str(user.pk)
    ended = 0
    for session in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
        if session.get_decoded().get("_auth_user_id") == target:
            session.delete()
            ended += 1
    return ended


def reserve_totp_attempt(user):
    # Only call after verifying the password (or a password-bound enrollment).
    # This still limits distributed guesses of the six-digit second factor.
    return _reserve_buckets([("totp-user:" + str(user.pk), 5)])


def release_attempt(reservations):
    """Refund only this request, including its IP slot; preserve prior failures."""
    for key, window in reservations or ():
        AuthenticationAttempt.objects.filter(key=key, window_started=window, attempts__gt=0).update(
            attempts=F("attempts") - 1)


def consume_code(device, code, timestamp=None):
    try:
        secret = decrypt_text(device.encrypted_secret)
        step = matching_step(secret, code, timestamp=timestamp, last_step=device.last_step)
    except (DecryptionError, ValueError, TypeError):
        return False
    if step is None:
        return False
    # Only one competing request can claim a step, even with a stale device object.
    changed = TOTPDevice.objects.filter(
        pk=device.pk, is_active=True, encrypted_secret=device.encrypted_secret, last_step__lt=step,
    ).update(last_step=step)
    if changed:
        device.last_step = step
    return bool(changed)


def _proof(user, device, session_key):
    return {"user_id": str(user.pk), "device_id": device.pk,
            "fingerprint": hashlib.sha256(
                (device.encrypted_secret + user.get_session_auth_hash() + str(session_key)).encode()).hexdigest()}


def mark_verified(request, user, device):
    request.session[MFA_SESSION_KEY] = signing.dumps(_proof(user, device, request.session.session_key), salt="admin-mfa")
    request.session.set_expiry(1800)


def is_verified(request):
    user = request.user
    if not user.is_authenticated or not user.is_active or not user.is_staff:
        return False
    token = request.session.get(MFA_SESSION_KEY)
    if not isinstance(token, str):
        return False
    device = TOTPDevice.objects.filter(user=user, is_active=True).first()
    if device is None:
        return False
    try:
        actual = signing.loads(token, salt="admin-mfa", max_age=1800)
    except signing.BadSignature:
        return False
    return actual == _proof(user, device, request.session.session_key)
