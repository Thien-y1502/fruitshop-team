import sqlite3
from unittest import mock
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import OperationalError
from django.http import Http404
from django.utils import timezone

from cart.models import Cart, CartItem
from catalog.models import Product
from catalog.validators import MAX_STOCK
from orders import lifecycle, services
from orders.models import Order, OrderItem
from . import LifecycleTestCase


class CancellationTests(LifecycleTestCase):
    def test_pending_refund_is_exact_and_does_not_rebuild_cart(self):
        order = self.placed()
        cart = Cart.objects.get(user=self.owner)
        cart_before = list(Cart.objects.values())
        item_before = list(OrderItem.objects.values())
        result = self.cancel(order)
        self.assertEqual((result.status, result.changed), ("cancelled", True))
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 200)
        self.assertEqual(list(OrderItem.objects.values()), item_before)
        self.assertEqual(list(Cart.objects.values()), cart_before)
        self.assertEqual(cart.items.count(), 0)

    def test_confirmed_refund_once_and_noop_does_not_check_capacity(self):
        order = self.placed()
        self.transition(order)
        self.cancel(order)
        Product.objects.filter(pk=self.product.pk).update(stock=MAX_STOCK)
        before = self.state()
        with mock.patch("orders.lifecycle._refund") as refund, mock.patch("orders.events.record_order_transition") as event:
            self.assertFalse(self.cancel(order).changed)
        refund.assert_not_called()
        event.assert_not_called()
        self.assertEqual(self.state(), before)

    def test_multiple_products_refunded_and_inactive_remains_inactive(self):
        order = self.placed(lines=[(self.product, 2), (self.second_product, 3)])
        Product.objects.filter(pk=self.product.pk).update(is_active=False, name="Tên mới", price=1)
        before_items = list(OrderItem.objects.values())
        total = order.total
        self.cancel(order)
        self.assertEqual(list(Product.objects.order_by("pk").values_list("stock", flat=True)), [200, 200])
        self.assertFalse(Product.objects.get(pk=self.product.pk).is_active)
        self.assertEqual(list(OrderItem.objects.values()), before_items)
        order.refresh_from_db()
        self.assertEqual(order.total, total)

    def test_exact_max_stock_is_allowed(self):
        order = self.placed()
        Product.objects.filter(pk=self.product.pk).update(stock=MAX_STOCK - 2)
        self.cancel(order)
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, MAX_STOCK)

    def test_one_overflow_aborts_all_lines_and_timestamps(self):
        order = self.placed(lines=[(self.product, 2), (self.second_product, 3)])
        Product.objects.filter(pk=self.second_product.pk).update(stock=MAX_STOCK - 2)
        before = self.state()
        with self.assertRaises(ValidationError):
            self.cancel(order)
        self.assertEqual(self.state(), before)

    def test_shipped_completed_cannot_cancel(self):
        for status in ("shipped", "completed"):
            order = self.make_order(status=status)
            before = self.state()
            with self.subTest(status=status), self.assertRaises(ValidationError):
                self.cancel(order)
            self.assertEqual(self.state(), before)

    def test_empty_order_is_rejected(self):
        order = Order.objects.create(user=self.owner, checkout_key=uuid4(), total=0)
        before = self.state()
        with self.assertRaises(ValidationError):
            self.cancel(order)
        self.assertEqual(self.state(), before)

    def test_corrupt_read_quantities_rejected_before_mutation(self):
        order = self.placed()
        line = order.items.get()
        for quantity in (0, -1, 101, 1.5, True):
            before = self.state()
            with self.subTest(quantity=quantity), mock.patch("orders.lifecycle._line_set", return_value=[(line.pk, line.product_id, quantity)]):
                with self.assertRaises(ValidationError):
                    self.cancel(order)
            self.assertEqual(self.state(), before)

    def test_new_cart_contents_and_timestamp_are_untouched(self):
        order = self.placed()
        from cart.services import add_item
        add_item(actor=self.owner, product_id=self.second_product.pk, quantity=4)
        before = (list(Cart.objects.values()), list(CartItem.objects.values()))
        self.cancel(order)
        self.assertEqual((list(Cart.objects.values()), list(CartItem.objects.values())), before)

    def test_checkout_replay_after_cancel_does_not_buy_again(self):
        order = self.placed()
        self.cancel(order)
        before = self.state()
        result = services.checkout(actor=self.owner, checkout_key=order.checkout_key)
        self.assertFalse(result.created)
        self.assertEqual(result.order_id, order.pk)
        self.assertEqual(self.state(), before)

    def test_inactive_and_foreign_customer_cannot_cancel(self):
        order = self.placed()
        with self.assertRaises(Http404):
            self.cancel(order, actor=self.other)
        get_user_model().objects.filter(pk=self.owner.pk).update(is_active=False)
        with self.assertRaises(PermissionDenied):
            self.cancel(order)

    def test_bad_id_rejected_before_order_lookup(self):
        with mock.patch.object(Order.objects, "filter", side_effect=AssertionError("Invalid ID queried")):
            for value in (-1, 0, True, "x", "9" * 100, 2**63):
                with self.subTest(value=value), self.assertRaises(Http404):
                    services.cancel_order(actor=self.owner, order_id=value)

    def test_pending_and_confirmed_counts(self):
        a, b = self.make_order(), self.make_order(status="confirmed")
        self.assertEqual(Order.objects.filter(user=self.owner, status="pending").count(), 1)
        self.cancel(b)
        self.assertEqual(Order.objects.filter(user=self.owner, status="pending").count(), 1)
        self.cancel(a)
        self.assertEqual(Order.objects.filter(user=self.owner, status="pending").count(), 0)

    def test_only_status_and_stock_timestamps_change(self):
        order = self.placed()
        before = self.state()
        self.cancel(order)
        after = self.state()
        for key in before:
            allowed = {"status", "updated_at"} if key == "orders.Order" else {"stock", "updated_at"} if key == "catalog.Product" else set()
            for left, right in zip(before[key], after[key]):
                changed = {name for name in left if left[name] != right[name]}
                self.assertTrue(changed <= allowed, (key, changed))

    def test_mutation_timestamps_use_explicit_clock_and_created_at_is_preserved(self):
        from datetime import timedelta
        order = self.placed()
        time = timezone.now() + timedelta(hours=1)
        with mock.patch("orders.lifecycle.timezone.now", return_value=time):
            self.cancel(order)
        original_created = order.created_at
        order.refresh_from_db()
        self.assertEqual(order.updated_at, time)
        self.assertEqual(order.created_at, original_created)
        self.assertEqual(Product.objects.get(pk=self.product.pk).updated_at, time)


class CancellationRecoveryTests(LifecycleTestCase):
    def assert_rollback(self, hook, *, after=False):
        order = self.placed(lines=[(self.product, 2), (self.second_product, 3)])
        before = self.state()
        original = getattr(lifecycle, hook)
        def fail(*args, **kwargs):
            if after:
                original(*args, **kwargs)
            raise RuntimeError("injected failure")
        with mock.patch("orders.lifecycle." + hook, side_effect=fail), self.assertRaises(RuntimeError):
            self.cancel(order)
        self.assertEqual(self.state(), before)

    def test_failure_after_all_refunds_rolls_back(self):
        self.assert_rollback("_refund", after=True)

    def test_failure_before_status_rolls_back(self):
        self.assert_rollback("_change_status")

    def test_failure_after_status_rolls_back(self):
        self.assert_rollback("_change_status", after=True)

    def test_failure_after_first_product_update_rolls_back(self):
        order = self.placed(lines=[(self.product, 2), (self.second_product, 3)])
        before = self.state()
        from django.db.models.query import QuerySet
        original = QuerySet.update
        def fail(query, **kwargs):
            value = original(query, **kwargs)
            if query.model is Product:
                raise RuntimeError("after first refund")
            return value
        with mock.patch.object(QuerySet, "update", new=fail), self.assertRaises(RuntimeError):
            self.cancel(order)
        self.assertEqual(self.state(), before)

    def test_conditional_write_mismatch_rolls_back(self):
        order = self.placed()
        from django.db.models.query import QuerySet
        original = QuerySet.update
        for model in (Product, Order):
            before = self.state()
            def miss(query, **kwargs):
                return 0 if query.model is model else original(query, **kwargs)
            with self.subTest(model=model), mock.patch.object(QuerySet, "update", new=miss), self.assertRaises(services.OrderConflictError):
                self.cancel(order)
            self.assertEqual(self.state(), before)

    def test_changed_owner_after_discovery_aborts(self):
        order = self.placed()
        before = self.state()
        original = lifecycle._lock_users
        def swap(*args):
            actor = original(*args)
            Order.objects.filter(pk=order.pk).update(user=self.other)
            return actor
        with mock.patch("orders.lifecycle._lock_users", side_effect=swap), self.assertRaises(services.OrderConflictError):
            self.cancel(order)
        self.assertEqual(self.state(), before)

    def test_changed_item_set_aborts(self):
        order = self.placed()
        before = self.state()
        original = lifecycle._line_set
        reads = []
        def changed(order_id):
            reads.append(order_id)
            lines = original(order_id)
            return [] if len(reads) == 2 else lines
        with mock.patch("orders.lifecycle._line_set", side_effect=changed), self.assertRaises(services.OrderConflictError):
            self.cancel(order)
        self.assertEqual(self.state(), before)

    def test_cancel_never_requests_locking_privileges_on_append_only_items(self):
        from django.db.models.query import QuerySet
        from django.test.utils import CaptureQueriesContext
        from django.db import connection
        from django.contrib.auth import get_user_model
        from orders.models import OrderItem

        order = self.placed()
        original = QuerySet.select_for_update
        locked = set()

        def restricted(query, *args, **kwargs):
            # SQLite discards FOR UPDATE during compilation. Guard the ORM
            # request too, so a regression cannot silently pass on SQLite.
            self.assertIsNot(query.model, OrderItem, "OrderItem must need SELECT only")
            locked.add(query.model)
            return original(query, *args, **kwargs)

        with mock.patch.object(QuerySet, "select_for_update", new=restricted):
            with CaptureQueriesContext(connection) as queries:
                self.assertTrue(self.cancel(order).changed)
                self.assertFalse(self.cancel(order).changed)
        self.assertTrue({get_user_model(), Product, Order}.issubset(locked))
        item_reads = [q["sql"] for q in queries if "orders_orderitem" in q["sql"].lower()]
        self.assertTrue(item_reads)
        self.assertTrue(all(sql.lstrip().upper().startswith("SELECT") for sql in item_reads))
        self.assertTrue(all("FOR UPDATE" not in sql.upper() for sql in item_reads))
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 200)

    def test_sqlite_lock_code_rolls_back_and_is_validation_subclass(self):
        order = self.placed()
        before = self.state()
        native = sqlite3.OperationalError("database is locked")
        native.sqlite_errorcode = sqlite3.SQLITE_BUSY
        error = OperationalError("injected lock")
        error.__cause__ = native
        with mock.patch("orders.lifecycle._change_status", side_effect=error), self.assertRaises(services.OrderBusyError) as caught:
            self.cancel(order)
        self.assertIsInstance(caught.exception, ValidationError)
        self.assertEqual(self.state(), before)

    def test_mysql_timeout_deadlock_codes_only_are_translated(self):
        order = self.placed()
        before = self.state()
        for code in (1205, 1213, 2013):
            expected = services.OrderBusyError if code in (1205, 1213) else OperationalError
            with self.subTest(code=code), mock.patch("orders.lifecycle.connection") as connection:
                connection.vendor = "mysql"
                with mock.patch("orders.lifecycle._change_status", side_effect=OperationalError(code, "injected")), self.assertRaises(expected):
                    self.cancel(order)
            self.assertEqual(self.state(), before)

    def test_unrecognized_db_error_is_not_swallowed(self):
        order = self.placed()
        before = self.state()
        with mock.patch("orders.lifecycle._change_status", side_effect=OperationalError("other")), self.assertRaises(OperationalError):
            self.cancel(order)
        self.assertEqual(self.state(), before)
