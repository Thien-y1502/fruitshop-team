"""Audit adapter contracts; real TV1 database integration remains unverified."""
import io
import logging
import sys
from types import ModuleType, SimpleNamespace
from unittest import mock
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.test import TransactionTestCase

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

    def test_replay_does_not_enqueue_duplicate_event(self):
        key = uuid4()
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            services.checkout(actor=self.owner, checkout_key=key)
            services.checkout(actor=self.owner, checkout_key=key)
        self.assertEqual(len(callbacks), 1)
        self.assertEqual(self.stream.getvalue().count("event=order_placed"), 1)

    def test_installed_audit_api_runs_in_same_transaction_with_real_order(self):
        observed = []
        def record(actor, event_type, object_type, object_id):
            self.assertTrue(connection.in_atomic_block)
            self.assertTrue(Order.objects.filter(pk=object_id).exists())
            self.assertEqual(CartItem.objects.filter(cart__user=actor).count(), 0)
            observed.append((actor.pk, event_type, object_type, object_id))

        api = mock.Mock(side_effect=record)
        with mock.patch("orders.events.apps", SimpleNamespace(is_installed=lambda label: label == "audit")):
            with mock.patch.dict(sys.modules, self.audit_contract(api)):
                with self.captureOnCommitCallbacks(execute=True) as callbacks:
                    result = services.checkout(actor=self.owner, checkout_key=uuid4())
        api.assert_called_once_with(self.owner, "order_placed", "Order", result.order_id)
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
