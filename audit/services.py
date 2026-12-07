"""Central security audit service for every team member (SR-19).

Each event is written to the append-only table and to the ``security.audit``
logger. Neither ever contains a username, a password or POST data.
"""

import json
import logging
import re

from django.utils.crypto import salted_hmac

from core.request_ip import client_ip
from .models import AuditEvent

logger = logging.getLogger("security.audit")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def subject_hmac(username):
    """Keyed hash of a submitted name: correlates attempts without storing the name."""
    name = (username or "").strip().casefold()
    if not name:
        return ""
    return salted_hmac("audit.subject", name[:150], algorithm="sha256").hexdigest()


def _clean_header(value, limit):
    return _CONTROL.sub("?", str(value or ""))[:limit]


def record_event(
    request,
    event,
    *legacy_args,
    actor=None,
    username="",
    object_type="",
    object_id=None,
):
    """Record a security event.

    ``record_event(request, event, actor=..., username=..., object_type=..., object_id=...)``
    is the normal form. ``record_event(actor, event, object_type, object_id)`` is the
    older TV2 form and is kept for compatibility.
    ``username`` is only used for anonymous events and is stored as an HMAC.
    """

    if legacy_args:
        if (
            len(legacy_args) != 2
            or actor is not None
            or username
            or object_type
            or object_id is not None
        ):
            raise TypeError("Invalid audit arguments")
        actor = request
        request = None
        object_type, object_id = legacy_args

    user_agent = ""
    if request is not None:
        user_agent = _clean_header(request.META.get("HTTP_USER_AGENT", ""), 512)
    ip = client_ip(request)

    entry = AuditEvent.objects.create(
        event=event,
        actor=actor,
        subject_hmac="" if actor is not None else subject_hmac(username),
        ip_address=ip,
        user_agent=user_agent,
        object_type=_clean_header(object_type, 64) if object_type else "",
        object_id=_clean_header(object_id, 64) if object_id is not None else "",
    )
    # json.dumps escapes CR/LF, so a crafted value cannot forge another log line.
    logger.info(
        "event=%s actor_id=%s object_type=%s object_id=%s ip=%s audit_id=%s",
        json.dumps(str(event), ensure_ascii=True),
        getattr(actor, "pk", None),
        json.dumps(entry.object_type, ensure_ascii=True),
        json.dumps(entry.object_id, ensure_ascii=True),
        ip,
        entry.pk,
    )
    return entry
