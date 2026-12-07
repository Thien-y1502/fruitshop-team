"""SR-19 integration: audit DB inside the transaction, fallback log after commit.

TV1 must keep audit writes on the same database/transaction and propagate errors.
Without audit installed, logging is best effort, not durable database evidence.
TV4 must configure security.orders at INFO when integrating production.
"""
import logging

from django.apps import apps
from django.db import transaction


logger = logging.getLogger("security.orders")


def request_kwargs(request):
    """Pass ``request`` on only when there is one, so the IP/User-Agent reach the audit (SR-19)."""
    return {} if request is None else {"request": request}


def record_order_placed(*, actor, order, request=None):
    if apps.is_installed("audit"):
        from audit.services import record_event

        record_event(request, "order_placed", actor=actor, object_type="Order", object_id=order.pk)
    else:
        actor_id, order_id = actor.pk, order.pk
        transaction.on_commit(
            lambda: logger.info("event=order_placed actor_id=%s object_type=Order object_id=%s", actor_id, order_id),
            robust=True,
        )


def record_order_transition(*, actor, order, request=None):
    """Emit only after an actual lifecycle change, within its transaction."""
    event_type = {
        "confirmed": "order_confirmed", "shipped": "order_shipped",
        "completed": "order_completed", "cancelled": "order_cancelled",
    }[order.status]
    if apps.is_installed("audit"):
        from audit.services import record_event

        record_event(request, event_type, actor=actor, object_type="Order", object_id=order.pk)
    else:
        actor_id, order_id = actor.pk, order.pk
        transaction.on_commit(
            lambda: logger.info("event=%s actor_id=%s object_type=Order object_id=%s", event_type, actor_id, order_id),
            robust=True,
        )
