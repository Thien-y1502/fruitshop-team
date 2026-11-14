"""Checkout with real Orders, inventory and carts; rollback at each write phase."""
import sqlite3
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock
from uuid import uuid4

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import OperationalError, models

from cart.models import Cart, CartItem
from catalog.models import Product
from orders import services
from orders.models import Order, OrderItem
from orders.tests import CheckoutTestCase


class CheckoutServiceTests(CheckoutTestCase):
    def submit(self, key=None, actor=None):
        return services.checkout(actor=actor or self.owner, checkout_key=uuid4() if key is None else key)

    def test_single_line_creates_real_order_snapshot_and_deducts_stock(self):
        cart = self.make_cart()
        result = self.submit()
        self.assertTrue(result.created)
        order = Order.objects.get(pk=result.order_id)
        line = order.items.get()
        self.assertEqual((order.user_id, order.status, order.total), (self.owner.pk, "pending", Decimal("130000.00")))
        self.assertEqual((line.product_name, line.product_slug, line.unit_price, line.quantity), ("Xoài", "xoai", Decimal("65000.00"), 2))
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 198)
        self.assertEqual(CartItem.objects.count(), 0)
        self.assertTrue(Cart.objects.filter(pk=cart.pk).exists())

    def test_multi_line_checkout_places_every_item_and_sum_matches(self):
        self.make_cart(lines=[(self.product, 2), (self.second_product, 3)])
        result = self.submit()
        order = Order.objects.get(pk=result.order_id)
        self.assertEqual(order.items.count(), 2)
        self.assertEqual(order.total, sum((line.line_total for line in order.items.all()), Decimal("0.00")))
        self.assertEqual(order.total, Decimal("160000.00"))
        self.assertEqual(Product.objects.get(pk=self.second_product.pk).stock, 197)
        self.assertEqual(CartItem.objects.count(), 0)

    def test_quantity_one_and_hundred_and_exact_stock(self):
        self.make_cart(lines=[(self.product, 100), (self.second_product, 1)])
        Product.objects.filter(pk=self.product.pk).update(stock=100)
        self.submit()
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 0)
        self.assertEqual(sorted(OrderItem.objects.values_list("quantity", flat=True)), [1, 100])

    def test_current_price_and_name_are_read_from_database(self):
        self.make_cart()
        Product.objects.filter(pk=self.product.pk).update(price=Decimal("70000.00"), name="Tên mới")
        with mock.patch("cart.services.get_cart_snapshot", side_effect=AssertionError("Snapshot must not authorize checkout")):
            self.submit()
        line = OrderItem.objects.get()
        self.assertEqual((line.unit_price, line.product_name), (Decimal("70000.00"), "Tên mới"))

    def test_zero_price_is_valid(self):
        self.make_cart()
        Product.objects.filter(pk=self.product.pk).update(price=Decimal("0.00"))
        self.submit()
        self.assertEqual(Order.objects.get().total, Decimal("0.00"))

    def test_maximum_whole_vnd_total_is_valid(self):
        self.make_cart(lines=[(self.product, 1)])
        Product.objects.filter(pk=self.product.pk).update(price=Decimal("9999999999.00"))
        self.submit()
        self.assertEqual(Order.objects.get().total, Decimal("9999999999.00"))

    def test_single_or_multiple_line_total_overflow_rejected(self):
        self.make_cart(lines=[(self.product, 2), (self.second_product, 1)])
        Product.objects.filter(pk=self.product.pk).update(price=Decimal("5000000000.00"))
        before = self.state()
        with self.assertRaises(ValidationError):
            self.submit()
        self.assertEqual(self.state(), before)
        CartItem.objects.filter(product=self.product).update(quantity=1)
        Product.objects.filter(pk=self.product.pk).update(price=Decimal("9999999999.00"))
        before = self.state()
        with self.assertRaises(ValidationError):
            self.submit()
        self.assertEqual(self.state(), before)

    def test_missing_or_empty_cart_does_not_create_anything(self):
        for empty_cart in (False, True):
            if empty_cart:
                self.make_cart(lines=[])
            before = self.state()
            with self.assertRaises(ValidationError):
                self.submit()
            self.assertEqual(self.state(), before)

    def test_one_inactive_line_rejects_whole_checkout_without_removal(self):
        self.make_cart(lines=[(self.product, 2), (self.second_product, 2)])
        Product.objects.filter(pk=self.second_product.pk).update(is_active=False)
        before = self.state()
        with self.assertRaises(ValidationError):
            self.submit()
        self.assertEqual(self.state(), before)

    def test_one_short_or_zero_stock_line_preserves_all_lines(self):
        self.make_cart(lines=[(self.product, 2), (self.second_product, 2)])
        for stock in (1, 0):
            Product.objects.filter(pk=self.second_product.pk).update(stock=stock)
            before = self.state()
            with self.assertRaises(ValidationError):
                self.submit()
            self.assertEqual(self.state(), before)

    def test_defensive_quantity_validation_on_corrupt_read_not_fake_orders(self):
        self.make_cart()
        item = CartItem.objects.get()
        self.product.refresh_from_db()
        before = self.state()
        for quantity in (0, -1, 101, 1.5, True, "1.0"):
            item.quantity = quantity
            with self.subTest(quantity=quantity), self.assertRaises(ValidationError):
                services._prepare_lines([item], {self.product.pk: self.product})
        self.assertEqual(self.state(), before)

    def test_defensive_price_validation_on_corrupt_read(self):
        self.make_cart()
        item = CartItem.objects.get()
        before = self.state()
        for price in (Decimal("-1.00"), Decimal("1.50"), Decimal("NaN"), Decimal("Infinity"), 1.0):
            self.product.price = price
            with self.subTest(price=price), self.assertRaises(ValidationError):
                services._prepare_lines([item], {self.product.pk: self.product})
        self.assertEqual(self.state(), before)

    def test_invalid_product_text_cannot_become_snapshot(self):
        self.make_cart()
        Product.objects.filter(pk=self.product.pk).update(name="   ")
        before = self.state()
        with self.assertRaises(ValidationError):
            self.submit()
        self.assertEqual(self.state(), before)

    def test_four_pending_allows_fifth(self):
        self.make_cart()
        for _ in range(4):
            self.make_order()
        self.submit()
        self.assertEqual(Order.objects.filter(user=self.owner, status="pending").count(), 5)

    def test_five_or_more_pending_rejects_new_order(self):
        self.make_cart()
        for _ in range(5):
            self.make_order()
        for count in (5, 6):
            if count == 6:
                self.make_order()
            before = self.state()
            with self.assertRaises(ValidationError):
                self.submit()
            self.assertEqual(self.state(), before)

    def test_other_statuses_and_other_users_pending_do_not_count(self):
        self.make_cart()
        for _ in range(5):
            self.make_order(actor=self.other)
            self.make_order(status="confirmed")
            self.make_order(status="completed")
        self.submit()
        self.assertEqual(Order.objects.filter(user=self.owner, status="pending").count(), 1)

    def test_success_touches_cart_and_product_timestamps_only_after_writes(self):
        cart = self.make_cart()
        created = cart.created_at
        timestamp = cart.updated_at + timedelta(minutes=1)
        with mock.patch("django.utils.timezone.now", return_value=timestamp):
            self.submit()
        cart.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(cart.updated_at, timestamp)
        self.assertEqual(cart.created_at, created)
        self.assertEqual(self.product.updated_at, timestamp)

    def test_failed_conditional_stock_update_rolls_back_everything(self):
        self.make_cart()
        before = self.state()
        original = services._deduct_stock

        def changed_inventory(lines):
            Product.objects.filter(pk=lines[0].product_id).update(stock=0)
            original(lines)

        with mock.patch("orders.services._deduct_stock", side_effect=changed_inventory):
            with self.assertRaises(ValidationError):
                self.submit()
        self.assertEqual(self.state(), before)

    def test_anonymous_and_disabled_users_are_denied(self):
        self.make_cart()
        type(self.owner).objects.filter(pk=self.owner.pk).update(is_active=False)
        before = self.state()
        for actor in (AnonymousUser(), self.owner):
            with self.assertRaises(PermissionDenied):
                services.checkout(actor=actor, checkout_key=uuid4())
        self.assertEqual(self.state(), before)

    def test_receipt_uses_immutable_snapshots_and_is_read_only(self):
        self.make_cart()
        result = self.submit()
        Product.objects.filter(pk=self.product.pk).update(name="Tên khác", slug="ten-khac", price=Decimal("1.00"), is_active=False)
        before = self.state()
        receipt = services.get_receipt(actor=self.owner, order_id=result.order_id)
        self.assertEqual((receipt.items[0].product_name, receipt.items[0].product_slug), ("Xoài", "xoai"))
        self.assertEqual(receipt.total, Decimal("130000.00"))
        self.assertEqual(self.state(), before)


class CheckoutAtomicityTests(CheckoutTestCase):
    def setUp(self):
        self.make_cart(lines=[(self.product, 2), (self.second_product, 3)])

    def assert_rollback(self, target, failure):
        before = self.state()
        with mock.patch(target, side_effect=failure):
            with self.assertRaises(RuntimeError):
                services.checkout(actor=self.owner, checkout_key=uuid4())
        self.assertEqual(self.state(), before)

    def test_failure_after_order_creation(self):
        def failure(order, lines):
            self.assertTrue(Order.objects.filter(pk=order.pk).exists())
            raise RuntimeError("after order")

        self.assert_rollback("orders.services._save_order_items", failure)

    def test_failure_after_partial_item_insertion(self):
        def failure(order, lines):
            lines[0].order = order
            OrderItem.objects.bulk_create(lines[:1])
            self.assertEqual(OrderItem.objects.count(), 1)
            raise RuntimeError("after first line")

        self.assert_rollback("orders.services._save_order_items", failure)

    def test_failure_after_first_stock_deduction(self):
        def failure(lines):
            line = lines[0]
            Product.objects.filter(pk=line.product_id).update(stock=models.F("stock") - line.quantity)
            raise RuntimeError("after first stock")

        self.assert_rollback("orders.services._deduct_stock", failure)

    def test_failure_after_all_stock_deductions(self):
        original = services._deduct_stock
        def failure(lines):
            original(lines)
            raise RuntimeError("after stock")

        self.assert_rollback("orders.services._deduct_stock", failure)

    def test_failure_after_cart_item_deletion(self):
        def failure(cart, items):
            CartItem.objects.filter(cart=cart).delete()
            raise RuntimeError("after clear")

        self.assert_rollback("orders.services._clear_cart", failure)

    def test_failure_after_cart_timestamp_update(self):
        original = services._clear_cart
        def failure(cart, items):
            original(cart, items)
            raise RuntimeError("after touch")

        self.assert_rollback("orders.services._clear_cart", failure)

    def test_failure_in_audit_step(self):
        self.assert_rollback("orders.events.record_order_placed", RuntimeError("audit unavailable"))

    def test_known_lock_errors_rollback_without_automatic_retry(self):
        before = self.state()
        cases = [("sqlite", code) for code in (5, 6, 517)] + [("mysql", code) for code in (1205, 1213)]
        for vendor, code in cases:
            error = OperationalError(code, "locked")
            if vendor == "sqlite":
                cause = sqlite3.OperationalError("locked")
                cause.sqlite_errorcode = code
                error.__cause__ = cause
            with self.subTest(vendor=vendor, code=code):
                with mock.patch("orders.services.connection", SimpleNamespace(vendor=vendor)):
                    with mock.patch("orders.services._deduct_stock", side_effect=error) as deduction:
                        with self.assertRaises(services.CheckoutBusyError):
                            services.checkout(actor=self.owner, checkout_key=uuid4())
                        deduction.assert_called_once()
                self.assertEqual(self.state(), before)

    def test_unknown_database_error_is_not_swallowed(self):
        before = self.state()
        with mock.patch("orders.services._deduct_stock", side_effect=OperationalError(9999, "other")):
            with self.assertRaises(OperationalError):
                services.checkout(actor=self.owner, checkout_key=uuid4())
        self.assertEqual(self.state(), before)
