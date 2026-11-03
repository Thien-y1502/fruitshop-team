"""Use TV1's audit API when installed; always emit a credential-free log."""
import logging
import json

from django.apps import apps
from core.request_ip import client_ip

logger = logging.getLogger("security.mfa")


def record_event(actor, event_type, object_type="TOTPDevice", object_id=None, *, request=None, username=""):
    context = {
        "username": (actor.get_username() if actor is not None else username)[:150],
        "ip_address": client_ip(request),
        "user_agent": request.META.get("HTTP_USER_AGENT", "")[:512] if request is not None else "",
    }
    # JSON escapes line breaks in untrusted names/headers. Never log POST data.
    logger.info("event=%s actor_id=%s object_type=%s object_id=%s context=%s",
                event_type, getattr(actor, "pk", None), object_type, object_id, json.dumps(context, ensure_ascii=True))
    if apps.is_installed("audit"):
        from audit.services import record_event as audit_record_event

        audit_record_event(request, event_type, actor=actor, username=username,
                           object_type=object_type, object_id=object_id)
