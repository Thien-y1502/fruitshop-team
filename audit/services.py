"""TV1 audit service, including compatibility with the original TV2 MFA API."""
import ipaddress
from enum import Enum

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import AuditEvent, AuditMinuteCounter


def _ip(value):
    try:
        return ipaddress.ip_address(value.strip()) if isinstance(value, str) else None
    except ValueError:
        return None


def _trusted_networks():
    # The platform owner must verify these CIDRs against the ingress setup.
    # Do not trust broad private ranges or XFF unconditionally.
    networks = []
    for cidr in getattr(settings, "TV1_TRUSTED_PROXY_CIDRS", ()):
        try:
            networks.append(ipaddress.ip_network(cidr, strict=False))
        except ValueError:
            continue
    return networks


def client_ip(request):
    """Use XFF only when REMOTE_ADDR is a configured trusted gateway.

    Right-to-left traversal prevents an untrusted XFF prefix being accepted.
    The caller never uses this address for an app-wide account lockout.
    """
    if request is None:
        return None
    remote = _ip(request.META.get("REMOTE_ADDR", ""))
    if remote is None:
        return None
    trusted = _trusted_networks()
    if not trusted or not any(remote in net for net in trusted):
        return str(remote)
    raw = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if not raw or len(raw) > 1024:
        return str(remote)
    hops = [_ip(p) for p in raw.split(",")]
    if not hops or any(hop is None for hop in hops) or len(hops) > 16:
        return str(remote)
    for hop in reversed(hops):
        if not any(hop in network for network in trusted):
            return str(hop)
    return str(remote)


def _hash_untrusted_identifier(raw):
    # HMAC avoids dictionary matching without access to the server secret.
    if not raw:
        return ""
    return salted_hmac(
        "fruitshop.tv1.audit.anonymous.v2",
        raw.strip().casefold()[:254], algorithm="sha256",
    ).hexdigest()


def record_event(request, event, *legacy_args, actor=None, username="",
                 object_type="", object_id=None):
    """Persist no secrets, passwords, raw failed-login identifiers or tokens.

    Also accept original TV2 adapter contract:
        record_event(actor, event_type, object_type, object_id)
    """
    if legacy_args:
        if (len(legacy_args) != 2 or actor is not None or username or
                object_type or object_id is not None):
            raise TypeError("Invalid legacy audit arguments")
        actor, request = request, None
        object_type, object_id = legacy_args

    verified_username = actor.get_username()[:150] if actor is not None else ""
    identifier_digest = "" if actor is not None else _hash_untrusted_identifier(username)
    # The header is client-controlled; only retain it for authenticated actors.
    user_agent = ""
    if request is not None and actor is not None:
        user_agent = request.META.get("HTTP_USER_AGENT", "")[:512]

    event_value = event.value if isinstance(event, Enum) else str(event)
    return AuditEvent.objects.create(
        event=event_value[:64], actor=actor, username=verified_username,
        identifier_hash=identifier_digest,
        ip_address=client_ip(request), user_agent=user_agent,
        object_type=str(object_type)[:64] if object_type else "",
        object_id=str(object_id)[:64] if object_id is not None else "",
    )


def aggregate_auth_signal(kind):
    """At most one aggregate row per minute per kind (no raw identifiers)."""
    minute = timezone.now().replace(second=0, microsecond=0)
    with transaction.atomic():
        bucket, _ = AuditMinuteCounter.objects.get_or_create(
            event=kind, minute=minute, defaults={"count": 0},
        )
        AuditMinuteCounter.objects.filter(pk=bucket.pk).update(count=F("count") + 1)
