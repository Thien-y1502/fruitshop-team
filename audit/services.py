
"""Central security audit service for TV1 and TV2."""

import ipaddress

from .models import AuditEvent


def client_ip(request):
    if request is None:
        return None

    raw = request.META.get("REMOTE_ADDR", "")

    try:
        return str(ipaddress.ip_address(raw))
    except (ValueError, TypeError):
        return None


def record_event(
    request,
    event,
    *legacy_args,
    actor=None,
    username="",
    object_type="",
    object_id=None,
):
    """Record TV1 and legacy TV2 security events."""

    if legacy_args:
        if (
            len(legacy_args) != 2
            or actor is not None
            or username
            or object_type
            or object_id is not None
        ):
            raise TypeError("Invalid audit arguments")

        # TV2 legacy API:
        # record_event(actor, event, object_type, object_id)
        actor = request
        request = None
        object_type, object_id = legacy_args

    if actor is not None:
        username = actor.get_username()

    user_agent = ""

    if request is not None:
        user_agent = request.META.get(
            "HTTP_USER_AGENT", ""
        )[:512]

    return AuditEvent.objects.create(
        event=event,
        actor=actor,
        username=(username or "")[:150],
        ip_address=client_ip(request),
        user_agent=user_agent,
        object_type=str(object_type)[:64] if object_type else "",
        object_id=str(object_id)[:64] if object_id is not None else "",
    )
