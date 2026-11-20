"""Explicit fallback unit tests and real installed Audit database contracts."""
from contextlib import contextmanager
import io
import logging
import sqlite3
import sys
from types import ModuleType, SimpleNamespace
from unittest import mock
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.apps import apps
from django.db import DatabaseError, connection, transaction
from django.test import TransactionTestCase, tag

from cart.models import Cart, CartItem
from catalog.models import Category, Product
from orders import events, services
from orders.models import Order
from orders.tests import CheckoutTestCase


class CheckoutAuditTests(CheckoutTestCase):
    def setUp(self):
        self.make_cart()
        self.stream = io.StringIO()
        handler = logging.StreamHandler(self.stream)
        events.logger.addHandler(handler)
        self.addCleanup(events.logger.removeHandler, handler)

    def audit_contract(self, record_event):
        package = ModuleType("audit")
        package.__path__ = []
        module = ModuleType("audit.services")
        module.record_event = record_event
        return {"audit": package, "audit.services": module}

    @mock.patch("orders.events.apps", SimpleNamespace(is_installed=lambda label: False))
    def test_fallback_uses_real_info_configuration_only_after_commit_callback(self):
        self.assertTrue(events.logger.isEnabledFor(logging.INFO))
        key = uuid4()
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            result = services.checkout(actor=self.owner, checkout_key=key)
            self.assertEqual(self.stream.getvalue(), "")
        self.assertEqual(len(callbacks), 1)
        message = self.stream.getvalue()
        self.assertIn("event=order_placed", message)
        self.assertIn(f"actor_id={self.owner.pk}", message)
        self.assertIn(f"object_id={result.order_id}", message)
        for forbidden in (self.owner.username, str(key), "password=", "session=", "192.0.2.1"):
            self.assertNotIn(forbidden, message)

    @mock.patch("orders.events.apps", SimpleNamespace(is_installed=lambda label: False))
    def test_outer_rollback_does_not_emit_success_log(self):
        before = self.state()
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            with self.assertRaises(RuntimeError):
                with transaction.atomic():
                    services.checkout(actor=self.owner, checkout_key=uuid4())
                    raise RuntimeError("rollback outer transaction")
        self.assertEqual(callbacks, [])
        self.assertEqual(self.stream.getvalue(), "")
        self.assertEqual(self.state(), before)

    @mock.patch("orders.events.apps", SimpleNamespace(is_installed=lambda label: False))
    def test_replay_does_not_enqueue_duplicate_event(self):
        key = uuid4()
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            services.checkout(actor=self.owner, checkout_key=key)
            services.checkout(actor=self.owner, checkout_key=key)
        self.assertEqual(len(callbacks), 1)
        self.assertEqual(self.stream.getvalue().count("event=order_placed"), 1)

    def test_installed_audit_api_runs_in_same_transaction_with_real_order(self):
        observed = []
        def record(request, event_type, *, actor, object_type, object_id):
            self.assertTrue(connection.in_atomic_block)
            self.assertTrue(Order.objects.filter(pk=object_id).exists())
            self.assertEqual(CartItem.objects.filter(cart__user=actor).count(), 0)
            observed.append((actor.pk, event_type, object_type, object_id))

        api = mock.Mock(side_effect=record)
        with mock.patch("orders.events.apps", SimpleNamespace(is_installed=lambda label: label == "audit")):
            with mock.patch.dict(sys.modules, self.audit_contract(api)):
                with self.captureOnCommitCallbacks(execute=True) as callbacks:
                    result = services.checkout(actor=self.owner, checkout_key=uuid4())
        api.assert_called_once_with(None, "order_placed", actor=self.owner, object_type="Order",
                                    object_id=result.order_id)
        self.assertEqual(observed, [(self.owner.pk, "order_placed", "Order", result.order_id)])
        self.assertEqual(callbacks, [])
        self.assertEqual(self.stream.getvalue(), "")

    def test_audit_api_failure_rolls_back_without_fallback(self):
        before = self.state()
        api = mock.Mock(side_effect=RuntimeError("audit unavailable"))
        with mock.patch("orders.events.apps", SimpleNamespace(is_installed=lambda label: True)):
            with mock.patch.dict(sys.modules, self.audit_contract(api)):
                with self.assertRaises(RuntimeError):
                    services.checkout(actor=self.owner, checkout_key=uuid4())
        self.assertEqual(self.state(), before)
        self.assertEqual(self.stream.getvalue(), "")

    def test_installed_audit_missing_api_is_not_silently_ignored(self):
        before = self.state()
        modules = self.audit_contract(None)
        del modules["audit.services"].record_event
        with mock.patch("orders.events.apps", SimpleNamespace(is_installed=lambda label: True)):
            with mock.patch.dict(sys.modules, modules):
                with self.assertRaises(ImportError):
                    services.checkout(actor=self.owner, checkout_key=uuid4())
        self.assertEqual(self.state(), before)
        self.assertEqual(self.stream.getvalue(), "")


class CheckoutActualCommitTests(TransactionTestCase):
    @mock.patch("orders.events.apps", SimpleNamespace(is_installed=lambda label: False))
    def test_log_callback_observes_order_only_after_real_commit(self):
        owner = get_user_model().objects.create_user("commit_owner")
        category = Category.objects.create(name="Trái cây", slug="trai-cay")
        product = Product.objects.create(category=category, name="Xoài", slug="xoai", price="1.00", stock=2, is_active=True)
        cart = Cart.objects.create(user=owner)
        CartItem.objects.create(cart=cart, product=product, quantity=1)
        observed = []

        class Observer(logging.Handler):
            def emit(self, record):
                observed.append((connection.in_atomic_block, Order.objects.filter(pk=record.args[1]).exists()))

        handler = Observer()
        events.logger.addHandler(handler)
        try:
            services.checkout(actor=owner, checkout_key=uuid4())
        finally:
            events.logger.removeHandler(handler)
        self.assertEqual(observed, [(False, True)])

    def test_installed_audit_survives_actual_commit_and_replay(self):
        from audit.models import AuditEvent

        self.assertTrue(apps.is_installed("audit"))
        owner = get_user_model().objects.create_user("audit_commit_owner")
        category = Category.objects.create(name="Trái cây", slug="trai-cay")
        product = Product.objects.create(
            category=category, name="Xoài", slug="xoai", price="1.00", stock=2, is_active=True,
        )
        cart = Cart.objects.create(user=owner)
        CartItem.objects.create(cart=cart, product=product, quantity=1)
        key = uuid4()
        self.assertFalse(connection.in_atomic_block)
        result = services.checkout(actor=owner, checkout_key=key)
        replay = services.checkout(actor=owner, checkout_key=key)
        self.assertFalse(connection.in_atomic_block)
        self.assertEqual((result.order_id, replay.order_id), (result.order_id, result.order_id))
        self.assertTrue(result.created)
        self.assertFalse(replay.created)
        row = AuditEvent.objects.get(event="order_placed", object_type="Order", object_id=str(result.order_id))
        self.assertEqual(row.actor_id, owner.pk)
        self.assertEqual(Product.objects.get(pk=product.pk).stock, 1)


class CheckoutInstalledAuditTests(CheckoutTestCase):
    """No mocked Audit API: writes and failures use the real SQLite engine."""

    def setUp(self):
        from audit.models import AuditEvent

        self.assertTrue(apps.is_installed("audit"))
        self.audit_model = AuditEvent
        self.make_cart()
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

    def test_real_audit_row_and_replay_are_atomic_and_unique(self):
        key = uuid4()
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            result = services.checkout(actor=self.owner, checkout_key=key)
            self.assertTrue(connection.in_atomic_block)
            row = self.audit_model.objects.get(event="order_placed", object_type="Order", object_id=str(result.order_id))
            self.assertEqual(row.actor_id, self.owner.pk)
            before_replay = self.state()
            replay = services.checkout(actor=self.owner, checkout_key=key)
        self.assertFalse(replay.created)
        self.assertEqual(replay.order_id, result.order_id)
        self.assertEqual(self.state(), before_replay)
        self.assertEqual(self.audit_model.objects.filter(object_type="Order", object_id=str(result.order_id)).count(), 1)
        self.assertEqual(callbacks, [])
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 198)

    def test_outer_rollback_removes_real_audit_and_business_changes_without_success_log(self):
        before = self.state()
        before_audit = list(self.audit_model.objects.order_by("pk").values())
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            with self.assertRaises(RuntimeError):
                with transaction.atomic():
                    result = services.checkout(actor=self.owner, checkout_key=uuid4())
                    self.assertTrue(self.audit_model.objects.filter(object_id=str(result.order_id), event="order_placed").exists())
                    raise RuntimeError("Abort outer checkout transaction")
        self.assertEqual(self.state(), before)
        self.assertEqual(list(self.audit_model.objects.order_by("pk").values()), before_audit)
        self.assertEqual(callbacks, [])
        self.assertEqual(self.stream.getvalue(), "")

    @tag("sqlite_audit_fault")
    def test_real_database_audit_rejection_rolls_back_and_preserves_key_for_retry(self):
        before = self.state()
        before_audit = list(self.audit_model.objects.order_by("pk").values())
        key = uuid4()
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            with self.deny_audit_insert() as denied:
                with self.assertRaises(DatabaseError):
                    services.checkout(actor=self.owner, checkout_key=key)
        self.assertTrue(denied, "The real Audit INSERT must be denied by SQLite")
        self.assertEqual(self.state(), before)
        self.assertEqual(list(self.audit_model.objects.order_by("pk").values()), before_audit)
        self.assertEqual(callbacks, [])
        self.assertEqual(self.stream.getvalue(), "")
        result = services.checkout(actor=self.owner, checkout_key=key)
        self.assertTrue(result.created)
        self.assertEqual(self.audit_model.objects.filter(event="order_placed", object_id=str(result.order_id)).count(), 1)
