"""Use TV1's audit API when installed; always emit a credential-free log."""
import logging

from django.apps import apps

logger = logging.getLogger("security.mfa")


def record_event(actor, event_type, object_type="TOTPDevice", object_id=None):
    logger.info("event=%s actor_id=%s object_type=%s object_id=%s",
                event_type, getattr(actor, "pk", None), object_type, object_id)
    if apps.is_installed("audit"):
        from audit.services import record_event as audit_record_event

        audit_record_event(actor, event_type, object_type, object_id)
