import hashlib
import hmac
from datetime import timedelta

from django.conf import settings
from django.core import signing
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


def reserve_attempts(username, remote_addr):
    """Atomic conditional increments also work when select_for_update is unavailable (SQLite)."""
    now = timezone.now()
    keys = [(bucket_key("account:" + username.casefold()), 5), (bucket_key("ip:" + remote_addr), 40)]
    for key, limit in keys:
        AuthenticationAttempt.objects.get_or_create(key=key, defaults={"window_started": now})
        AuthenticationAttempt.objects.filter(key=key, window_started__lte=now - WINDOW).update(
            attempts=0, window_started=now)
        if not AuthenticationAttempt.objects.filter(key=key, attempts__lt=limit).update(attempts=F("attempts") + 1):
            return None
    return keys[0][0]


def clear_failures(key):
    AuthenticationAttempt.objects.filter(key=key).update(attempts=0)


def release_attempt(key):
    """A correct first factor is not a failure and must not erase earlier failures."""
    AuthenticationAttempt.objects.filter(key=key, attempts__gt=0).update(attempts=F("attempts") - 1)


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
