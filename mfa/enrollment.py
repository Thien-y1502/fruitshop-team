import hashlib
import hmac

from django.utils import timezone

from .models import TOTPEnrollmentGrant


def token_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def valid_grant(user, digest):
    grant = TOTPEnrollmentGrant.objects.filter(user=user, expires_at__gt=timezone.now()).first()
    if (grant and hmac.compare_digest(grant.token_digest, digest)
            and hmac.compare_digest(grant.auth_hash, user.get_session_auth_hash())):
        return grant
    return None
