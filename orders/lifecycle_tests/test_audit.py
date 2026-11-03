import io
import logging
import sys
from types import ModuleType, SimpleNamespace
from unittest import mock

from django.db import connection, transaction
from django.test import TransactionTestCase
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
        def record(actor, event_type, object_type, object_id):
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
