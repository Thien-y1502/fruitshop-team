from contextlib import contextmanager
import io
import logging
import sqlite3
import sys
from types import ModuleType, SimpleNamespace
from unittest import mock

from django.apps import apps
from django.db import DatabaseError, connection, transaction
from django.test import TransactionTestCase, tag
from django.contrib.auth import get_user_model
from catalog.models import Category, Product
from cart.models import Cart, CartItem
from uuid import uuid4

from orders import events, services
from orders.models import Order
from . import LifecycleTestCase


class LifecycleAuditTests(LifecycleTestCase):
    def setUp(self):
        self.order = self.placed()
        self.stream = io.StringIO()
        handler = logging.StreamHandler(self.stream)
        events.logger.addHandler(handler)
        self.addCleanup(events.logger.removeHandler, handler)

    def contract(self, api):
        package = ModuleType("audit")
        package.__path__ = []
        module = ModuleType("audit.services")
        if api is not None:
            module.record_event = api
        return {"audit": package, "audit.services": module}

    @mock.patch("orders.events.apps", SimpleNamespace(is_installed=lambda label: False))
    def test_four_event_types_logged_only_after_commit(self):
        self.assertTrue(events.logger.isEnabledFor(logging.INFO))
        actions = [(lambda: self.transition(self.order), "order_confirmed"),
                   (lambda: self.transition(self.order, "shipped"), "order_shipped"),
                   (lambda: self.transition(self.order, "completed"), "order_completed")]
        second = self.make_order()
        actions.append((lambda: self.cancel(second), "order_cancelled"))
        for action, event in actions:
            self.stream.seek(0)
            self.stream.truncate()
            with self.subTest(event=event), self.captureOnCommitCallbacks(execute=True) as callbacks:
                action()
                self.assertEqual(self.stream.getvalue(), "")
            self.assertEqual(len(callbacks), 1)
            self.assertIn("event=" + event, self.stream.getvalue())
            for forbidden in (self.staff.username, self.owner.username, str(self.order.checkout_key), "password", "session", "192.0.2.1"):
                self.assertNotIn(forbidden, self.stream.getvalue())

    @mock.patch("orders.events.apps", SimpleNamespace(is_installed=lambda label: False))
    def test_noops_do_not_register_callback(self):
        self.transition(self.order)
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self.transition(self.order)
        self.assertEqual(callbacks, [])
        self.assertEqual(self.stream.getvalue(), "")
        self.cancel(self.order)
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self.cancel(self.order)
        self.assertEqual(callbacks, [])

    @mock.patch("orders.events.apps", SimpleNamespace(is_installed=lambda label: False))
    def test_outer_rollback_removes_event_and_refund(self):
        before = self.state()
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            with self.assertRaises(RuntimeError):
                with transaction.atomic():
                    self.cancel(self.order)
                    raise RuntimeError("outer abort")
        self.assertEqual(callbacks, [])
        self.assertEqual(self.stream.getvalue(), "")
        self.assertEqual(self.state(), before)

    def test_installed_api_observes_mutation_inside_transaction(self):
        observed = []
        def record(request, event_type, *, actor, object_type, object_id):
            self.assertTrue(connection.in_atomic_block)
            self.assertEqual(Order.objects.get(pk=object_id).status, "cancelled")
            observed.append((actor.pk, event_type, object_type, object_id))
        api = mock.Mock(side_effect=record)
        with mock.patch("orders.events.apps", SimpleNamespace(is_installed=lambda label: True)), mock.patch.dict(sys.modules, self.contract(api)):
            with self.captureOnCommitCallbacks(execute=True) as callbacks:
                self.cancel(self.order)
        self.assertEqual(observed, [(self.owner.pk, "order_cancelled", "Order", self.order.pk)])
        self.assertEqual(callbacks, [])
        self.assertEqual(self.stream.getvalue(), "")

    def test_missing_or_broken_audit_api_rolls_back_without_fallback(self):
        for api, expected in ((None, ImportError), (mock.Mock(side_effect=RuntimeError("audit unavailable")), RuntimeError)):
            for operation in (lambda: self.cancel(self.order), lambda: self.transition(self.order)):
                before = self.state()
                with self.subTest(api=api, operation=operation), mock.patch("orders.events.apps", SimpleNamespace(is_installed=lambda label: True)):
                    with mock.patch.dict(sys.modules, self.contract(api)), self.assertRaises(expected):
                        operation()
                self.assertEqual(self.state(), before)
                self.assertEqual(self.stream.getvalue(), "")

    @mock.patch("orders.events.apps", SimpleNamespace(is_installed=lambda label: False))
    def test_checkout_placed_helper_keeps_original_log_format(self):
        with mock.patch.object(events.logger, "info") as log:
            with self.captureOnCommitCallbacks(execute=True):
                events.record_order_placed(actor=self.owner, order=self.order)
        log.assert_called_once_with("event=order_placed actor_id=%s object_type=Order object_id=%s", self.owner.pk, self.order.pk)


class LifecycleRealCommitTests(TransactionTestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("real_commit_customer")
        category = Category.objects.create(name="Trái cây", slug="trai-cay")
        self.product = Product.objects.create(category=category, name="Xoài", slug="xoai", price=1, stock=10, is_active=True)
        cart = Cart.objects.create(user=self.owner)
        CartItem.objects.create(cart=cart, product=self.product, quantity=2)
        self.order = Order.objects.get(pk=services.checkout(actor=self.owner, checkout_key=uuid4()).order_id)

    @mock.patch("orders.events.apps", SimpleNamespace(is_installed=lambda label: False))
    def test_event_handler_observes_refund_only_after_real_commit(self):
        observed = []
        class Observer(logging.Handler):
            def emit(handler, record):
                observed.append((connection.in_atomic_block,
                    Order.objects.get(pk=self.order.pk).status,
                    Product.objects.get(pk=self.product.pk).stock))
        handler = Observer()
        events.logger.addHandler(handler)
        self.addCleanup(events.logger.removeHandler, handler)
        services.cancel_order(actor=self.owner, order_id=self.order.pk)
        self.assertEqual(observed, [(False, "cancelled", 10)])

    def test_installed_audit_refund_survives_actual_commit_without_duplicate_event(self):
        from audit.models import AuditEvent

        self.assertTrue(apps.is_installed("audit"))
        self.assertFalse(connection.in_atomic_block)
        result = services.cancel_order(actor=self.owner, order_id=self.order.pk)
        replay = services.cancel_order(actor=self.owner, order_id=self.order.pk)
        self.assertTrue(result.changed)
        self.assertFalse(replay.changed)
        self.assertFalse(connection.in_atomic_block)
        self.assertEqual(Order.objects.get(pk=self.order.pk).status, "cancelled")
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 10)
        rows = AuditEvent.objects.filter(object_type="Order", object_id=str(self.order.pk)).order_by("pk")
        self.assertEqual(list(rows.values_list("event", "actor_id")), [
            ("order_placed", self.owner.pk), ("order_cancelled", self.owner.pk),
        ])

    def test_lost_actual_commit_ack_is_recovered_by_status_without_second_refund(self):
        from django.db import OperationalError
        real_commit = connection.commit
        def lose_ack():
            real_commit()
            raise OperationalError("lost acknowledgement after real commit")
        with mock.patch.object(connection, "commit", side_effect=lose_ack):
            with self.assertRaises(OperationalError):
                services.cancel_order(actor=self.owner, order_id=self.order.pk)
        self.assertEqual(Order.objects.get(pk=self.order.pk).status, "cancelled")
        result = services.cancel_order(actor=self.owner, order_id=self.order.pk)
        self.assertFalse(result.changed)
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 10)


class LifecycleInstalledAuditTests(LifecycleTestCase):
    """Real Audit rows and SQLite-denied INSERTs, never a mocked Audit service."""

    def setUp(self):
        from audit.models import AuditEvent

        self.assertTrue(apps.is_installed("audit"))
        self.audit_model = AuditEvent
        self.order = self.placed()
        self.stream = io.StringIO()
        handler = logging.StreamHandler(self.stream)
        events.logger.addHandler(handler)
        self.addCleanup(events.logger.removeHandler, handler)

    @contextmanager
    def deny_audit_insert(self):
        self.assertEqual(connection.vendor, "sqlite")
        denied = []

        def authorizer(action, table, column, database, trigger):
            if action == sqlite3.SQLITE_INSERT and table == self.audit_model._meta.db_table:
                denied.append(table)
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        connection.ensure_connection()
        connection.connection.set_authorizer(authorizer)
        try:
            yield denied
        finally:
            connection.connection.set_authorizer(None)

    def test_real_events_and_noops_keep_correct_actors_and_snapshots(self):
        before_snapshot = list(self.order.items.order_by("pk").values())
        for status, event in (("confirmed", "order_confirmed"), ("shipped", "order_shipped"), ("completed", "order_completed")):
            result = self.transition(self.order, status)
            before_replay = self.state()
            self.assertTrue(result.changed)
            self.assertFalse(self.transition(self.order, status).changed)
            self.assertEqual(self.state(), before_replay)
            row = self.audit_model.objects.get(event=event, object_type="Order", object_id=str(self.order.pk))
            self.assertEqual(row.actor_id, self.staff.pk)
        self.assertEqual(list(self.order.items.order_by("pk").values()), before_snapshot)
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 198)
        second = self.make_order()
        self.assertTrue(self.cancel(second).changed)
        self.assertFalse(self.cancel(second).changed)
        row = self.audit_model.objects.get(event="order_cancelled", object_type="Order", object_id=str(second.pk))
        self.assertEqual(row.actor_id, self.owner.pk)
        self.assertEqual(self.audit_model.objects.filter(object_type="Order", object_id=str(self.order.pk)).count(), 4)

    def test_outer_rollback_removes_real_cancel_event_and_refund_without_success_log(self):
        before = self.state()
        before_audit = list(self.audit_model.objects.order_by("pk").values())
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            with self.assertRaises(RuntimeError):
                with transaction.atomic():
                    self.cancel(self.order)
                    self.assertTrue(self.audit_model.objects.filter(event="order_cancelled", object_id=str(self.order.pk)).exists())
                    raise RuntimeError("Abort outer cancellation transaction")
        self.assertEqual(self.state(), before)
        self.assertEqual(list(self.audit_model.objects.order_by("pk").values()), before_audit)
        self.assertEqual(callbacks, [])
        self.assertEqual(self.stream.getvalue(), "")

    @tag("sqlite_audit_fault")
    def test_database_rejection_rolls_back_transition_and_refund_and_allows_retry(self):
        for operation in (lambda: self.transition(self.order), lambda: self.cancel(self.order)):
            before = self.state()
            before_audit = list(self.audit_model.objects.order_by("pk").values())
            with self.captureOnCommitCallbacks(execute=True) as callbacks:
                with self.deny_audit_insert() as denied:
                    with self.assertRaises(DatabaseError):
                        operation()
            self.assertTrue(denied, "The real Audit INSERT must be denied by SQLite")
            self.assertEqual(self.state(), before)
            self.assertEqual(list(self.audit_model.objects.order_by("pk").values()), before_audit)
            self.assertEqual(callbacks, [])
            self.assertEqual(self.stream.getvalue(), "")
        self.assertTrue(self.transition(self.order).changed)
        self.assertTrue(self.cancel(self.order).changed)
        self.assertFalse(self.cancel(self.order).changed)
        self.assertEqual(list(self.audit_model.objects.filter(
            object_type="Order", object_id=str(self.order.pk),
        ).order_by("pk").values_list("event", flat=True)), ["order_placed", "order_confirmed", "order_cancelled"])
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 200)
