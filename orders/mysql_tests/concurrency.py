"""Real MySQL 8.4 Checkout transactions, explicitly selected on the CLI.

TV5 must provision the isolated server with deadlock detection enabled and a
lock-wait timeout <= 5s for the bounded native timeout test. Tests do not change
server/session configuration. Each worker owns/closes a separate connection.
No SQL locks or Order models are mocked; execute_wrapper only observes real SQL.
The commit-recovery probe injects a lost acknowledgement after a real commit;
physical network interruption still needs TV5's integration environment.
"""
import threading
from decimal import Decimal
from unittest import mock
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import OperationalError, close_old_connections, connection, connections, models, transaction
from django.test import TransactionTestCase

from cart.models import Cart, CartItem
from cart.services import add_item, remove_item, set_quantity
from catalog.models import Category, Product
from orders import services
from orders.models import Order, OrderItem


class CheckoutConcurrencyTests(TransactionTestCase):
    timeout = 15

    @classmethod
    def setUpClass(cls):
        if connection.vendor != "mysql":
            raise ImproperlyConfigured("Checkout concurrency requires MySQL 8.4, never SQLite.")
        if connection.mysql_is_mariadb or connection.mysql_version[:2] != (8, 4):
            raise ImproperlyConfigured("Checkout concurrency requires MySQL 8.4.")
        super().setUpClass()

    def setUp(self):
        self.owner = get_user_model().objects.create_user("checkout_concurrent_a")
        self.other = get_user_model().objects.create_user("checkout_concurrent_b")
        category = Category.objects.create(name="Trái cây", slug="trai-cay")
        self.product = Product.objects.create(
            category=category, name="Xoài", slug="xoai", price=Decimal("10.00"), stock=10, is_active=True
        )
        self.second_product = Product.objects.create(
            category=category, name="Táo", slug="tao", price=Decimal("20.00"), stock=10, is_active=True
        )

    def cart(self, actor, products=None):
        cart = Cart.objects.create(user=actor)
        for product in ([self.product] if products is None else products):
            CartItem.objects.create(cart=cart, product=product, quantity=1)
        return cart

    def pending(self, count):
        for _ in range(count):
            order = Order.objects.create(user=self.owner, checkout_key=uuid4(), total=Decimal("10.00"))
            OrderItem.objects.create(
                order=order, product=self.product, product_name=self.product.name,
                product_slug=self.product.slug, unit_price=Decimal("10.00"), quantity=1,
            )

    def submit(self, actor=None, key=None):
        return services.checkout(actor=actor or self.owner, checkout_key=uuid4() if key is None else key)

    def worker(self, results, index, operation):
        close_old_connections()
        try:
            results[index] = ("ok", operation())
        except ValidationError as error:
            results[index] = ("validation", error)
        except services.CheckoutBusyError as error:
            results[index] = ("busy", error)
        except OperationalError as error:
            results[index] = ("db_error", error)
        except Exception as error:
            results[index] = ("error", error)
        finally:
            connections.close_all()

    def parallel(self, *operations):
        barrier = threading.Barrier(len(operations), timeout=self.timeout)
        results = {}
        workers = []
        for index, operation in enumerate(operations):
            def run(callback=operation):
                barrier.wait()
                return callback()

            worker = threading.Thread(target=self.worker, args=(results, index, run), daemon=True)
            workers.append(worker)
            worker.start()
        for worker in workers:
            worker.join(self.timeout)
            self.assertFalse(worker.is_alive(), "Concurrent operation timed out")
        self.assertEqual(len(results), len(operations), results)
        return results

    def ordered(self, first, second, *, product_lock=False):
        ready, release, attempted = threading.Event(), threading.Event(), threading.Event()
        results = {}

        def first_transaction():
            with transaction.atomic():
                if product_lock:
                    Product.objects.select_for_update().get(pk=self.product.pk)
                else:
                    get_user_model().objects.select_for_update().get(pk=self.owner.pk)
                failure, value = None, None
                try:
                    value = first()
                except Exception as error:
                    failure = error
                ready.set()
                if not release.wait(self.timeout):
                    raise AssertionError("First transaction release timed out")
                if failure is not None:
                    raise failure
                return value

        def second_transaction():
            attempted.set()
            return second()

        a = threading.Thread(target=self.worker, args=(results, 0, first_transaction), daemon=True)
        b = threading.Thread(target=self.worker, args=(results, 1, second_transaction), daemon=True)
        a.start()
        try:
            self.assertTrue(ready.wait(self.timeout), f"First worker not ready: {results}")
            b.start()
            self.assertTrue(attempted.wait(self.timeout))
        finally:
            release.set()
            a.join(self.timeout)
            if b.ident is not None:
                b.join(self.timeout)
        self.assertFalse(a.is_alive())
        self.assertFalse(b.is_alive())
        self.assertEqual(len(results), 2, results)
        return results

    def test_two_customers_cannot_buy_last_unit_twice(self):
        Product.objects.filter(pk=self.product.pk).update(stock=1)
        a, b = self.cart(self.owner), self.cart(self.other)
        before = {cart.pk: cart.updated_at for cart in (a, b)}
        results = self.parallel(lambda: self.submit(self.owner), lambda: self.submit(self.other))
        self.assertEqual(sorted(status for status, _ in results.values()), ["ok", "validation"], results)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(OrderItem.objects.count(), 1)
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 0)
        losing_cart = CartItem.objects.get().cart
        self.assertEqual(losing_cart.updated_at, before[losing_cart.pk])

    def test_opposite_cart_line_order_uses_consistent_product_lock_order(self):
        Product.objects.all().update(stock=1)
        self.cart(self.owner, [self.product, self.second_product])
        self.cart(self.other, [self.second_product, self.product])
        results = self.parallel(lambda: self.submit(self.owner), lambda: self.submit(self.other))
        self.assertEqual(sorted(status for status, _ in results.values()), ["ok", "validation"], results)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(OrderItem.objects.count(), 2)
        self.assertEqual(CartItem.objects.count(), 2)
        self.assertEqual(list(Product.objects.values_list("stock", flat=True)), [0, 0])

    def test_concurrent_same_key_returns_single_order_and_single_deduction(self):
        self.cart(self.owner)
        key = uuid4()
        results = self.parallel(lambda: self.submit(key=key), lambda: self.submit(key=key))
        self.assertTrue(all(status == "ok" for status, _ in results.values()), results)
        first, second = results[0][1], results[1][1]
        self.assertEqual(first.order_id, second.order_id)
        self.assertEqual({first.created, second.created}, {True, False})
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 9)

    def test_concurrent_different_keys_cannot_buy_same_cart_twice(self):
        self.cart(self.owner)
        results = self.parallel(lambda: self.submit(), lambda: self.submit())
        self.assertEqual(sorted(status for status, _ in results.values()), ["ok", "validation"], results)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 9)

    def test_pending_cap_serializes_even_if_cart_is_refilled_between_checkouts(self):
        self.cart(self.owner)
        self.pending(4)

        def checkout_then_refill():
            result = self.submit()
            add_item(actor=self.owner, product_id=self.product.pk, quantity=1)
            return result

        results = self.ordered(checkout_then_refill, lambda: self.submit())
        self.assertEqual(results[0][0], "ok", results)
        self.assertEqual(results[1][0], "validation", results)
        self.assertEqual(Order.objects.filter(user=self.owner, status="pending").count(), 5)
        self.assertEqual(CartItem.objects.get().quantity, 1)
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 9)

    def test_cart_add_after_checkout_stays_in_new_cart_contents(self):
        cart = self.cart(self.owner)
        results = self.ordered(
            lambda: self.submit(),
            lambda: add_item(actor=self.owner, product_id=self.second_product.pk, quantity=1),
        )
        self.assertTrue(all(status == "ok" for status, _ in results.values()), results)
        self.assertEqual(OrderItem.objects.get().product_id, self.product.pk)
        self.assertEqual(CartItem.objects.get(cart=cart).product_id, self.second_product.pk)

    def test_cart_update_before_checkout_is_read_as_current_quantity(self):
        cart = self.cart(self.owner)
        item = cart.items.get()
        results = self.ordered(
            lambda: set_quantity(actor=self.owner, item_id=item.pk, quantity=3), lambda: self.submit()
        )
        self.assertTrue(all(status == "ok" for status, _ in results.values()), results)
        self.assertEqual(OrderItem.objects.get().quantity, 3)
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 7)

    def test_cart_remove_before_checkout_leaves_no_purchase(self):
        item = self.cart(self.owner).items.get()
        results = self.ordered(lambda: remove_item(actor=self.owner, item_id=item.pk), lambda: self.submit())
        self.assertEqual(results[0][0], "ok", results)
        self.assertEqual(results[1][0], "validation", results)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 10)

    def test_concurrent_inventory_change_is_observed_under_product_lock(self):
        self.cart(self.owner)
        results = self.ordered(
            lambda: Product.objects.filter(pk=self.product.pk).update(price=Decimal("15.00")),
            lambda: self.submit(), product_lock=True,
        )
        self.assertTrue(all(status == "ok" for status, _ in results.values()), results)
        self.assertEqual(OrderItem.objects.get().unit_price, Decimal("15.00"))

    def test_concurrent_deactivation_rejects_whole_checkout(self):
        cart = self.cart(self.owner)
        results = self.ordered(
            lambda: Product.objects.filter(pk=self.product.pk).update(is_active=False),
            lambda: self.submit(), product_lock=True,
        )
        self.assertEqual(results[0][0], "ok", results)
        self.assertEqual(results[1][0], "validation", results)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(cart.items.count(), 1)
        self.assertEqual(Cart.objects.get(pk=cart.pk).updated_at, cart.updated_at)

    def test_rollback_releases_mutex_and_failed_key_can_then_succeed(self):
        self.cart(self.owner)
        key = uuid4()
        def fail_after_checkout():
            self.submit(key=key)
            raise RuntimeError("rollback first transaction")

        results = self.ordered(fail_after_checkout, lambda: self.submit(key=key))
        self.assertEqual(results[0][0], "error", results)
        self.assertIsInstance(results[0][1], RuntimeError)
        self.assertEqual(results[1][0], "ok", results)
        self.assertTrue(results[1][1].created)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 9)

    def test_native_deadlock_rolls_back_loser_without_partial_order(self):
        cart = self.cart(self.owner, [self.product, self.second_product])
        low_locked, high_locked = threading.Event(), threading.Event()
        low_id, high_id = sorted([self.product.pk, self.second_product.pk])

        def checkout_worker():
            def observe(execute, sql, params, many, context):
                value = execute(sql, params, many, context)
                if "catalog_product" in sql.lower() and "FOR UPDATE" in sql.upper() and params and params[0] == low_id:
                    low_locked.set()
                    if not high_locked.wait(self.timeout):
                        raise AssertionError("Inventory worker did not lock second product")
                return value

            with connection.execute_wrapper(observe):
                return self.submit()

        def inventory_worker():
            with transaction.atomic():
                Product.objects.select_for_update().get(pk=high_id)
                Product.objects.filter(pk=high_id).update(stock=models.F("stock") - 1)
                high_locked.set()
                if not low_locked.wait(self.timeout):
                    raise AssertionError("Checkout did not lock first product")
                Product.objects.select_for_update().get(pk=low_id)

        results = self.parallel(checkout_worker, inventory_worker)
        losers = [(status, error) for status, error in results.values() if status != "ok"]
        self.assertEqual(len(losers), 1, results)
        status, error = losers[0]
        self.assertIn(status, ("busy", "db_error"), results)
        native = error.__cause__ if status == "busy" else error
        self.assertEqual(native.args[0], 1213, results)
        if results[0][0] == "ok":
            self.assertEqual(Order.objects.count(), 1)
            self.assertEqual(OrderItem.objects.count(), 2)
            self.assertEqual(cart.items.count(), 0)
        else:
            self.assertEqual(Order.objects.count(), 0)
            self.assertEqual(OrderItem.objects.count(), 0)
            self.assertEqual(cart.items.count(), 2)

    def test_native_lock_timeout_rolls_back_and_same_key_recovers(self):
        cart = self.cart(self.owner)
        key = uuid4()
        ready, release = threading.Event(), threading.Event()
        results = {}

        def inventory_locker():
            with transaction.atomic():
                Product.objects.select_for_update().get(pk=self.product.pk)
                ready.set()
                if not release.wait(self.timeout):
                    raise AssertionError("Inventory release timed out")

        locker = threading.Thread(target=self.worker, args=(results, 0, inventory_locker), daemon=True)
        checkout = threading.Thread(target=self.worker, args=(results, 1, lambda: self.submit(key=key)), daemon=True)
        locker.start()
        try:
            self.assertTrue(ready.wait(self.timeout))
            checkout.start()
            checkout.join(10)
            self.assertFalse(checkout.is_alive(), "TV5 must provision a test lock-wait timeout <= 5s; tests never change it")
        finally:
            release.set()
            locker.join(self.timeout)
            if checkout.ident is not None:
                checkout.join(self.timeout)
        self.assertFalse(locker.is_alive())
        self.assertFalse(checkout.is_alive())
        self.assertEqual(results[1][0], "busy", results)
        self.assertEqual(results[1][1].__cause__.args[0], 1205)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(Cart.objects.get(pk=cart.pk).updated_at, cart.updated_at)
        self.assertEqual(cart.items.count(), 1)
        result = self.submit(key=key)
        self.assertTrue(result.created)
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 9)

    def test_lost_commit_acknowledgement_recovers_using_persisted_key(self):
        cart = self.cart(self.owner)
        key = uuid4()
        real_commit = connection.commit

        def commit_then_lose_ack():
            real_commit()
            raise OperationalError(2013, "injected lost commit acknowledgement")

        with mock.patch.object(connection, "commit", side_effect=commit_then_lose_ack) as commit:
            with self.assertRaises(OperationalError):
                self.submit(key=key)
            commit.assert_called_once()
        order = Order.objects.get()
        add_item(actor=self.owner, product_id=self.second_product.pk, quantity=1)
        before = list(cart.items.values())
        result = self.submit(key=key)
        self.assertFalse(result.created)
        self.assertEqual(result.order_id, order.pk)
        self.assertEqual(list(cart.items.values()), before)
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 9)
