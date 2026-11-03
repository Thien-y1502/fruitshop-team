"""FR-04/SR-09/SR-10, inactive policy and atomic Cart timestamp updates."""
import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import OperationalError
from django.http import Http404

from catalog.models import Product
from cart import services
from cart.models import Cart, CartItem
from cart.tests import CartTestCase


BASE = datetime(2026, 11, 3, tzinfo=timezone.utc)


class CartServiceTests(CartTestCase):
    def add(self, quantity=1, actor=None, product_id=None):
        return services.add_item(
            actor=actor or self.owner, product_id=self.product.pk if product_id is None else product_id,
            quantity=quantity,
        )

    def test_empty_snapshot_does_not_create_cart(self):
        snapshot = services.get_cart_snapshot(actor=self.owner)
        self.assertIsNone(snapshot.cart_id)
        self.assertEqual(snapshot.items, ())
        self.assertEqual(snapshot.total, Decimal("0.00"))
        self.assertFalse(snapshot.has_unavailable_items)
        self.assertEqual(Cart.objects.count(), 0)

    def test_first_add_creates_cart_and_does_not_reserve_stock(self):
        item = self.add(3)
        self.assertEqual((Cart.objects.count(), CartItem.objects.count()), (1, 1))
        self.assertEqual(item.quantity, 3)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 200)

    def test_repeated_add_accumulates_in_single_item(self):
        first = self.add(3)
        second = self.add(2)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(second.quantity, 5)
        self.assertEqual(CartItem.objects.count(), 1)

    def test_quantity_boundaries_and_absolute_updates(self):
        item = self.add(1)
        for quantity in (100, 2, 1):
            item = services.set_quantity(actor=self.owner, item_id=item.pk, quantity=quantity)
            self.assertEqual(item.quantity, quantity)

    def test_two_users_carts_are_independent_and_do_not_reserve_inventory(self):
        Product.objects.filter(pk=self.product.pk).update(stock=5)
        first = self.add(4)
        second = self.add(4, actor=self.other)
        self.assertNotEqual(first.cart_id, second.cart_id)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 5)

    def test_preview_reads_current_price_with_decimal_math(self):
        item = self.add(3)
        snapshot = services.get_cart_snapshot(actor=self.owner)
        self.assertEqual(snapshot.total, Decimal("195000.00"))
        self.assertIsInstance(snapshot.total, Decimal)
        Product.objects.filter(pk=self.product.pk).update(price=Decimal("0.00"), name="Tên mới")
        snapshot = services.get_cart_snapshot(actor=self.owner)
        self.assertEqual(snapshot.total, Decimal("0.00"))
        self.assertEqual(snapshot.items[0].name, "Tên mới")
        self.assertEqual(snapshot.items[0].item_id, item.pk)

    def test_preview_total_is_not_cut_to_order_decimal_limit(self):
        Product.objects.filter(pk=self.product.pk).update(price=Decimal("9999999999.00"))
        self.add(100)
        self.assertEqual(services.get_cart_snapshot(actor=self.owner).total, Decimal("999999999900.00"))

    def test_inactive_and_short_stock_lines_remain_visible_without_writes(self):
        item = self.add(3)
        before_item = CartItem.objects.values().get(pk=item.pk)
        before_cart = Cart.objects.values().get(pk=item.cart_id)
        Product.objects.filter(pk=self.product.pk).update(is_active=False, stock=1)
        snapshot = services.get_cart_snapshot(actor=self.owner)
        self.assertEqual(snapshot.items[0].issues, ("inactive", "insufficient_stock"))
        self.assertTrue(snapshot.has_unavailable_items)
        self.assertEqual(CartItem.objects.values().get(pk=item.pk), before_item)
        self.assertEqual(Cart.objects.values().get(pk=item.cart_id), before_cart)
        Product.objects.filter(pk=self.product.pk).update(is_active=True, stock=20)
        self.assertFalse(services.get_cart_snapshot(actor=self.owner).has_unavailable_items)

    def test_inactive_allows_strict_decrease_within_stock(self):
        item = self.add(5)
        Product.objects.filter(pk=self.product.pk).update(is_active=False, stock=3)
        result = services.set_quantity(actor=self.owner, item_id=item.pk, quantity=3)
        self.assertEqual(result.quantity, 3)

    def test_inactive_equal_or_increased_quantity_is_rejected(self):
        item = self.add(5)
        Product.objects.filter(pk=self.product.pk).update(is_active=False)
        before_cart = Cart.objects.values().get(pk=item.cart_id)
        before_item = CartItem.objects.values().get(pk=item.pk)
        for quantity in (5, 6):
            with self.subTest(quantity=quantity), self.assertRaises(ValidationError):
                services.set_quantity(actor=self.owner, item_id=item.pk, quantity=quantity)
            self.assertEqual(Cart.objects.values().get(pk=item.cart_id), before_cart)
            self.assertEqual(CartItem.objects.values().get(pk=item.pk), before_item)

    def test_inactive_decrease_still_above_stock_is_rejected(self):
        item = self.add(5)
        Product.objects.filter(pk=self.product.pk).update(is_active=False, stock=2)
        before = Cart.objects.values().get(pk=item.cart_id)
        with self.assertRaises(ValidationError):
            services.set_quantity(actor=self.owner, item_id=item.pk, quantity=3)
        self.item_unchanged(item, 5, before)

    def item_unchanged(self, item, quantity, cart_values):
        item.refresh_from_db()
        self.assertEqual(item.quantity, quantity)
        self.assertEqual(Cart.objects.values().get(pk=item.cart_id), cart_values)

    def test_inactive_zero_stock_cannot_update_but_can_remove(self):
        item = self.add(5)
        Product.objects.filter(pk=self.product.pk).update(is_active=False, stock=0)
        with self.assertRaises(ValidationError):
            services.set_quantity(actor=self.owner, item_id=item.pk, quantity=1)
        services.remove_item(actor=self.owner, item_id=item.pk)
        self.assertEqual(CartItem.objects.count(), 0)
        self.assertEqual(Cart.objects.count(), 1)

    def test_active_short_stock_quantity_must_be_repaired_or_removed(self):
        item = self.add(10)
        Product.objects.filter(pk=self.product.pk).update(stock=5)
        with self.assertRaises(ValidationError):
            services.set_quantity(actor=self.owner, item_id=item.pk, quantity=8)
        services.set_quantity(actor=self.owner, item_id=item.pk, quantity=5)
        self.assertFalse(services.get_cart_snapshot(actor=self.owner).has_unavailable_items)

    def test_failed_first_add_does_not_leave_empty_cart(self):
        for changes in ({"stock": 0}, {"stock": 1}, {"stock": 100, "is_active": False}):
            Product.objects.filter(pk=self.product.pk).update(**changes)
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                self.add(2)
            self.assertEqual(Cart.objects.count(), 0)
            self.assertEqual(CartItem.objects.count(), 0)

    def test_add_checks_resulting_quantity_against_cap_and_stock(self):
        item = self.add(99)
        before = Cart.objects.values().get(pk=item.cart_id)
        with self.assertRaises(ValidationError):
            self.add(2)
        self.item_unchanged(item, 99, before)
        Product.objects.filter(pk=self.product.pk).update(stock=99)
        with self.assertRaises(ValidationError):
            self.add(1)
        self.item_unchanged(item, 99, before)

    def test_inactive_repeat_add_is_rejected(self):
        item = self.add(3)
        Product.objects.filter(pk=self.product.pk).update(is_active=False)
        before = Cart.objects.values().get(pk=item.cart_id)
        with self.assertRaises(ValidationError):
            self.add(1)
        self.item_unchanged(item, 3, before)

    def test_cross_owner_cart_and_items_are_404(self):
        item = self.add(3)
        for operation in (
            lambda: services.get_cart_snapshot(actor=self.other, cart_id=item.cart_id),
            lambda: services.set_quantity(actor=self.other, item_id=item.pk, quantity="bad"),
            lambda: services.remove_item(actor=self.other, item_id=item.pk),
        ):
            with self.assertRaises(Http404):
                operation()
        self.assertEqual(Cart.objects.count(), 1)

    def test_missing_objects_are_404_without_creating_cart(self):
        for operation in (
            lambda: services.get_cart_snapshot(actor=self.owner, cart_id=999999),
            lambda: services.add_item(actor=self.owner, product_id=999999, quantity=1),
            lambda: services.set_quantity(actor=self.owner, item_id=999999, quantity=1),
            lambda: services.remove_item(actor=self.owner, item_id=999999),
        ):
            with self.assertRaises(Http404):
                operation()
        self.assertEqual(Cart.objects.count(), 0)

    def test_invalid_ids_rejected_before_any_service_query(self):
        for value in (0, -1, True, 1.5, "01", "9223372036854775808", "9" * 100, "' OR '1'='1"):
            for operation in (
                lambda: services.get_cart_snapshot(actor=self.owner, cart_id=value),
                lambda: services.add_item(actor=self.owner, product_id=value, quantity=1),
                lambda: services.set_quantity(actor=self.owner, item_id=value, quantity=1),
                lambda: services.remove_item(actor=self.owner, item_id=value),
            ):
                with self.subTest(value=value), self.assertNumQueries(0), self.assertRaises(Http404):
                    operation()

    def test_anonymous_and_disabled_users_cannot_use_services(self):
        item = self.add()
        type(self.owner).objects.filter(pk=self.owner.pk).update(is_active=False)
        for actor in (AnonymousUser(), self.owner):
            for operation in (
                lambda: services.get_cart_snapshot(actor=actor),
                lambda: services.add_item(actor=actor, product_id=self.product.pk, quantity=1),
                lambda: services.set_quantity(actor=actor, item_id=item.pk, quantity=1),
                lambda: services.remove_item(actor=actor, item_id=item.pk),
            ):
                with self.assertRaises(PermissionDenied):
                    operation()

    def test_every_successful_mutation_touches_cart_timestamp(self):
        with mock.patch("django.utils.timezone.now", return_value=BASE):
            item = self.add(5)
        cart = Cart.objects.get(pk=item.cart_id)
        self.assertEqual(cart.updated_at, BASE)
        created = cart.created_at
        operations = (
            lambda: self.add(1),
            lambda: services.set_quantity(actor=self.owner, item_id=item.pk, quantity=4),
            lambda: services.remove_item(actor=self.owner, item_id=item.pk),
        )
        for index, operation in enumerate(operations, 1):
            timestamp = BASE + timedelta(minutes=index)
            with mock.patch("django.utils.timezone.now", return_value=timestamp):
                operation()
            cart.refresh_from_db()
            self.assertEqual(cart.updated_at, timestamp)
            self.assertEqual(cart.created_at, created)

    def test_new_line_on_existing_cart_touches_timestamp(self):
        first = self.add()
        Cart.objects.filter(pk=first.cart_id).update(updated_at=BASE)
        product = Product.objects.create(category=self.category, name="Táo", slug="tao", price="1.00", stock=10, is_active=True)
        timestamp = BASE + timedelta(minutes=1)
        with mock.patch("django.utils.timezone.now", return_value=timestamp):
            services.add_item(actor=self.owner, product_id=product.pk, quantity=1)
        self.assertEqual(Cart.objects.get(pk=first.cart_id).updated_at, timestamp)

    def test_successful_inactive_decrease_touches_timestamp(self):
        item = self.add(5)
        Cart.objects.filter(pk=item.cart_id).update(updated_at=BASE)
        Product.objects.filter(pk=self.product.pk).update(is_active=False)
        timestamp = BASE + timedelta(minutes=1)
        with mock.patch("django.utils.timezone.now", return_value=timestamp):
            services.set_quantity(actor=self.owner, item_id=item.pk, quantity=2)
        self.assertEqual(Cart.objects.get(pk=item.cart_id).updated_at, timestamp)

    def test_read_and_failed_mutations_preserve_timestamp(self):
        item = self.add(3)
        before = Cart.objects.values().get(pk=item.cart_id)
        services.get_cart_snapshot(actor=self.owner)
        self.assertEqual(Cart.objects.values().get(pk=item.cart_id), before)
        for quantity in (0, 101, 1.5, True, "1.0", None):
            with self.subTest(quantity=quantity), self.assertRaises(ValidationError):
                services.set_quantity(actor=self.owner, item_id=item.pk, quantity=quantity)
            self.item_unchanged(item, 3, before)

    def test_failure_after_touch_rolls_back_item_and_cart_for_all_mutations(self):
        item = self.add(3)
        before_cart = Cart.objects.values().get(pk=item.cart_id)
        before_item = CartItem.objects.values().get(pk=item.pk)
        original = services._touch_cart

        def fail_after_touch(cart):
            original(cart)
            raise RuntimeError("failure before commit")

        for operation in (
            lambda: self.add(1),
            lambda: services.set_quantity(actor=self.owner, item_id=item.pk, quantity=2),
            lambda: services.remove_item(actor=self.owner, item_id=item.pk),
        ):
            with mock.patch("cart.services._touch_cart", side_effect=fail_after_touch):
                with self.assertRaises(RuntimeError):
                    operation()
            self.assertEqual(Cart.objects.values().get(pk=item.cart_id), before_cart)
            self.assertEqual(CartItem.objects.values().get(pk=item.pk), before_item)

    def test_failure_after_first_add_touch_leaves_no_cart(self):
        original = services._touch_cart
        def fail_after_touch(cart):
            original(cart)
            raise RuntimeError("before commit")

        with mock.patch("cart.services._touch_cart", side_effect=fail_after_touch):
            with self.assertRaises(RuntimeError):
                self.add()
        self.assertEqual(Cart.objects.count(), 0)
        self.assertEqual(CartItem.objects.count(), 0)

    def test_sqlite_lock_errors_are_classified_and_rollback_without_retry(self):
        item = self.add(3)
        before = Cart.objects.values().get(pk=item.cart_id)
        for code in (5, 6, 517):
            cause = sqlite3.OperationalError("locked")
            cause.sqlite_errorcode = code
            error = OperationalError("locked")
            error.__cause__ = cause
            with mock.patch("cart.services.connection", SimpleNamespace(vendor="sqlite")), mock.patch("cart.services._touch_cart", side_effect=error) as touch:
                with self.assertRaises(services.CartBusyError):
                    self.add(1)
            touch.assert_called_once()
            self.item_unchanged(item, 3, before)

    def test_unknown_database_error_is_not_swallowed(self):
        item = self.add(3)
        before = Cart.objects.values().get(pk=item.cart_id)
        with mock.patch("cart.services._touch_cart", side_effect=OperationalError("other DB error")):
            with self.assertRaises(OperationalError):
                self.add(1)
        self.item_unchanged(item, 3, before)

    def test_mysql_lock_code_classification_without_mysql_connection(self):
        with mock.patch("cart.services.connection", SimpleNamespace(vendor="mysql")):
            for code in (1205, 1213):
                self.assertTrue(services._is_lock_conflict(OperationalError(code, "lock failure")))
            self.assertFalse(services._is_lock_conflict(OperationalError(9999, "not a lock failure")))
