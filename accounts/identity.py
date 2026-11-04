"""Keyed, non-reversible identifiers for throttling and audit correlation."""
from django.utils.crypto import salted_hmac


def normalize_identifier(value):
    return (value or "").strip().casefold()[:254]


def identifier_hash(kind, value):
    # Never store untrusted username/email values in failed-auth audit records.
    return salted_hmac(
        "fruitshop.tv1.identity.v2",
        f"{kind}:{normalize_identifier(value)}",
        algorithm="sha256",
    ).hexdigest()
