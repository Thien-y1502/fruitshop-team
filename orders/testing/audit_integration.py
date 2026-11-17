"""SR-19 acceptance against TV1's real Audit DB; failures remain visible.

No mocked audit service, logger or app registry. Explicit module, not part of
unit-test discovery: TV1 defects must be reported separately from TV3 regressions.
"""
from django.apps import apps
from audit.models import AuditEvent
from orders.lifecycle_tests import LifecycleTestCase


class RealAuditPrivacyTests(LifecycleTestCase):
    def setUp(self):
        self.assertTrue(apps.is_installed("audit"))
        self.order = self.placed()

    def assert_event(self, event, actor):
        rows = AuditEvent.objects.filter(
            event=event, object_type="Order", object_id=str(self.order.pk),
        )
        self.assertEqual(rows.count(), 1)
        row = rows.get()
        self.assertEqual(row.actor_id, actor.pk)
        # Do not print the username in a failing assertion/log.
        self.assertFalse(bool(row.username), "SR-19: Audit DB contains a plaintext username")

    def test_placed_omits_plaintext_username(self):
        self.assert_event("order_placed", self.owner)

    def test_confirmed_omits_plaintext_username(self):
        self.transition(self.order)
        self.assert_event("order_confirmed", self.staff)

    def test_shipped_omits_plaintext_username(self):
        self.transition(self.order)
        self.transition(self.order, "shipped")
        self.assert_event("order_shipped", self.staff)

    def test_completed_omits_plaintext_username(self):
        self.transition(self.order)
        self.transition(self.order, "shipped")
        self.transition(self.order, "completed")
        self.assert_event("order_completed", self.staff)

    def test_cancelled_omits_plaintext_username(self):
        self.cancel(self.order)
        self.assert_event("order_cancelled", self.owner)
