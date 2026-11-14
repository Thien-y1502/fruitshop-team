"""Unexecuted until TV5 provisions an isolated MySQL 8.4 instance.

Run orders.lifecycle_tests AND this module under lifecycle_mysql_settings.
Native lock tests require deadlock detection and lock-wait timeout <= 5 seconds
provisioned by TV5. Tests never change isolation level or server/session settings.
Every worker has a separate connection; events have bounded waits, no sleeps.
Lost acknowledgement is injected after a real commit; physical network failure
and production privileges still require TV5's independent integration evidence.
"""
import threading
from unittest import mock
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import OperationalError, close_old_connections, connection, connections, models, transaction
from django.test import TransactionTestCase

from cart.models import Cart, CartItem
from catalog.models import Product
from catalog.validators import MAX_STOCK
from orders import lifecycle, services
from orders.models import Order
from . import concurrency as checkout_probes


class LifecycleConcurrencyTests(TransactionTestCase):
    timeout = 15
    parallel = checkout_probes.CheckoutConcurrencyTests.parallel
    ordered = checkout_probes.CheckoutConcurrencyTests.ordered

    @classmethod
    def setUpClass(cls):
        if connection.vendor != "mysql":
            raise ImproperlyConfigured("Orders lifecycle concurrency requires MySQL 8.4, never SQLite.")
        if connection.mysql_is_mariadb or connection.mysql_version[:2] != (8, 4):
            raise ImproperlyConfigured("Orders lifecycle concurrency requires MySQL 8.4.")
        super().setUpClass()

    def setUp(self):
        checkout_probes.CheckoutConcurrencyTests.setUp(self)
        self.staff = get_user_model().objects.create_user("lifecycle_staff", is_staff=True)
        self.staff.user_permissions.add(Permission.objects.get(content_type__app_label="orders", codename="change_order"))

    def worker(self, results, index, operation):
        close_old_connections()
        try:
            results[index] = ("ok", operation())
        except services.OrderBusyError as error:
            results[index] = ("busy", error)
        except ValidationError as error:
            results[index] = ("validation", error)
        except OperationalError as error:
            results[index] = ("db_error", error)
        except Exception as error:
            results[index] = ("error", error)
        finally:
            connections.close_all()

    def placed(self, *, actor=None, products=None):
        user = actor or self.owner
        cart, _ = Cart.objects.get_or_create(user=user)
        for product in products or [self.product]:
            CartItem.objects.create(cart=cart, product=product, quantity=1)
        result = services.checkout(actor=user, checkout_key=uuid4())
        return Order.objects.get(pk=result.order_id)

    def cancel(self, order, *, actor=None):
        return services.cancel_order(actor=actor or self.owner, order_id=order.pk)

    def transition(self, order, target="confirmed", *, actor=None):
        return services.transition_order(actor=actor or self.staff, order_id=order.pk, target_status=target)

    def assert_ok(self, results):
        self.assertTrue(all(state == "ok" for state, _ in results.values()), results)

    def test_two_cancellations_refund_once(self):
        order = self.placed()
        result = self.parallel(lambda: self.cancel(order), lambda: self.cancel(order))
        self.assert_ok(result)
        self.assertEqual({value.changed for _, value in result.values()}, {True, False})
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 10)
        self.assertEqual(Order.objects.get(pk=order.pk).status, "cancelled")

    def test_cancel_and_confirm_in_both_orders(self):
        first = self.placed()
        results = self.ordered(lambda: self.transition(first), lambda: self.cancel(first))
        self.assert_ok(results)
        self.assertEqual(Order.objects.get(pk=first.pk).status, "cancelled")
        second = self.placed()
        results = self.ordered(lambda: self.cancel(second), lambda: self.transition(second))
        self.assertEqual([results[i][0] for i in (0, 1)], ["ok", "validation"], results)
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 10)

    def test_cancel_and_ship_never_ship_refunded_order(self):
        first = self.placed()
        self.transition(first)
        results = self.ordered(lambda: self.cancel(first), lambda: self.transition(first, "shipped"))
        self.assertEqual([results[i][0] for i in (0, 1)], ["ok", "validation"], results)
        second = self.placed()
        self.transition(second)
        results = self.ordered(lambda: self.transition(second, "shipped"), lambda: self.cancel(second))
        self.assertEqual([results[i][0] for i in (0, 1)], ["ok", "validation"], results)
        self.assertEqual(Order.objects.get(pk=second.pk).status, "shipped")
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 9)

    def test_same_target_concurrently_has_one_change_one_noop(self):
        order = self.placed()
        for target in ("confirmed", "shipped", "completed"):
            results = self.parallel(lambda: self.transition(order, target), lambda: self.transition(order, target))
            self.assert_ok(results)
            self.assertEqual({value.changed for _, value in results.values()}, {True, False})
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 9)

    def test_different_targets_recheck_source_after_wait(self):
        order = self.placed()
        results = self.ordered(lambda: self.transition(order, "shipped"), lambda: self.transition(order))
        self.assertEqual([results[i][0] for i in (0, 1)], ["validation", "ok"], results)
        self.assertEqual(Order.objects.get(pk=order.pk).status, "confirmed")

    def test_staff_handling_each_others_orders_lock_users_consistently(self):
        permission = Permission.objects.get(content_type__app_label="orders", codename="change_order")
        for user in (self.owner, self.other):
            get_user_model().objects.filter(pk=user.pk).update(is_staff=True)
            user.user_permissions.add(permission)
        first, second = self.placed(), self.placed(actor=self.other)
        results = self.parallel(lambda: self.transition(first, actor=self.other), lambda: self.transition(second, actor=self.owner))
        self.assert_ok(results)
        self.assertEqual(Order.objects.filter(status="confirmed").count(), 2)

    def test_two_orders_refund_same_product_without_lost_addition(self):
        a, b = self.placed(), self.placed(actor=self.other)
        results = self.parallel(lambda: self.cancel(a), lambda: self.cancel(b, actor=self.other))
        self.assert_ok(results)
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 10)

    def test_capacity_only_allows_one_of_two_refunds(self):
        a, b = self.placed(), self.placed(actor=self.other)
        Product.objects.filter(pk=self.product.pk).update(stock=MAX_STOCK - 1)
        results = self.parallel(lambda: self.cancel(a), lambda: self.cancel(b, actor=self.other))
        self.assertEqual(sorted(state for state, _ in results.values()), ["ok", "validation"], results)
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, MAX_STOCK)
        self.assertEqual(Order.objects.filter(status="cancelled").count(), 1)

    def test_stock_editor_before_and_after_refund(self):
        order = self.placed()
        results = self.ordered(
            lambda: Product.objects.filter(pk=self.product.pk).update(stock=20),
            lambda: self.cancel(order), product_lock=True,
        )
        self.assert_ok(results)
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 21)
        # An absolute edit serialized after the refund is a separate mutation.
        Product.objects.filter(pk=self.product.pk).update(stock=12)
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 12)

    def test_checkout_and_cancel_share_pending_mutex(self):
        orders = [self.placed() for _ in range(5)]
        cart = Cart.objects.get(user=self.owner)
        CartItem.objects.create(cart=cart, product=self.product, quantity=1)
        results = self.ordered(lambda: self.cancel(orders[0]), lambda: services.checkout(actor=self.owner, checkout_key=uuid4()))
        self.assert_ok(results)
        self.assertEqual(Order.objects.filter(user=self.owner, status="pending").count(), 5)
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 5)

    def test_other_users_checkout_waits_for_refunded_stock(self):
        order = self.placed()
        Product.objects.filter(pk=self.product.pk).update(stock=0)
        cart = Cart.objects.create(user=self.other)
        CartItem.objects.create(cart=cart, product=self.product, quantity=1)
        # Cancellation holds its real User and Product locks until the outside
        # transaction releases them; the other customer must observe the refund.
        results = self.ordered(lambda: self.cancel(order), lambda: services.checkout(actor=self.other, checkout_key=uuid4()))
        self.assert_ok(results)
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 0)
        self.assertEqual(Order.objects.filter(status="pending").count(), 1)

    def test_native_timeout_rolls_back_and_retry_recovers(self):
        order = self.placed()
        ready, release = threading.Event(), threading.Event()
        results = {}
        def inventory_locker():
            with transaction.atomic():
                Product.objects.select_for_update().get(pk=self.product.pk)
                ready.set()
                if not release.wait(self.timeout):
                    raise AssertionError("Inventory release timed out")
        locker = threading.Thread(target=self.worker, args=(results, 0, inventory_locker), daemon=True)
        cancel = threading.Thread(target=self.worker, args=(results, 1, lambda: self.cancel(order)), daemon=True)
        locker.start()
        try:
            self.assertTrue(ready.wait(self.timeout))
            cancel.start()
            cancel.join(10)
            self.assertFalse(cancel.is_alive(), "TV5 must provision native lock-wait timeout <= 5s")
        finally:
            release.set()
            locker.join(self.timeout)
            if cancel.ident is not None:
                cancel.join(self.timeout)
        self.assertFalse(locker.is_alive())
        self.assertFalse(cancel.is_alive())
        self.assertEqual(results[1][0], "busy", results)
        self.assertEqual(results[1][1].__cause__.args[0], 1205)
        self.assertEqual(Order.objects.get(pk=order.pk).status, "pending")
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 9)
        self.assertTrue(self.cancel(order).changed)
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, 10)

    def test_native_deadlock_does_not_leave_partial_refund(self):
        order = self.placed(products=[self.product, self.second_product])
        low, high = sorted([self.product.pk, self.second_product.pk])
        low_locked, high_locked = threading.Event(), threading.Event()
        def cancel_worker():
            def observe(execute, sql, params, many, context):
                value = execute(sql, params, many, context)
                if "catalog_product" in sql.lower() and "FOR UPDATE" in sql.upper() and params and params[0] == low:
                    low_locked.set()
                    if not high_locked.wait(self.timeout):
                        raise AssertionError("Inventory worker did not lock second Product")
                return value
            with connection.execute_wrapper(observe):
                return self.cancel(order)
        def editor_worker():
            with transaction.atomic():
                Product.objects.select_for_update().get(pk=high)
                Product.objects.filter(pk=high).update(stock=models.F("stock") - 1)
                high_locked.set()
                if not low_locked.wait(self.timeout):
                    raise AssertionError("Cancellation did not lock first Product")
                Product.objects.select_for_update().get(pk=low)
        results = self.parallel(cancel_worker, editor_worker)
        losers = [(status, error) for status, error in results.values() if status != "ok"]
        self.assertEqual(len(losers), 1, results)
        state, error = losers[0]
        self.assertIn(state, ("busy", "db_error"))
        self.assertEqual((error.__cause__ if state == "busy" else error).args[0], 1213)
        if results[0][0] == "ok":
            self.assertEqual(Order.objects.get(pk=order.pk).status, "cancelled")
            self.assertEqual(list(Product.objects.order_by("pk").values_list("stock", flat=True)), [10, 10])
        else:
            self.assertEqual(Order.objects.get(pk=order.pk).status, "pending")
            self.assertEqual(Product.objects.get(pk=low).stock, 9)
            self.assertEqual(Product.objects.get(pk=high).stock, 8)

    def test_error_after_partial_refund_releases_locks_for_retry(self):
        order = self.placed(products=[self.product, self.second_product])
        def failing():
            from django.db.models.query import QuerySet
            real = QuerySet.update
            def fail(query, **kwargs):
                value = real(query, **kwargs)
                if query.model is Product:
                    raise RuntimeError("after first refund")
                return value
            with mock.patch.object(QuerySet, "update", new=fail):
                return self.cancel(order)
        # Global fault injection is removed before the first transaction releases
        # the User mutex and the second worker reaches its Product writes.
        results = self.ordered(failing, lambda: self.cancel(order))
        self.assertEqual([results[i][0] for i in (0, 1)], ["error", "ok"], results)
        self.assertEqual(list(Product.objects.order_by("pk").values_list("stock", flat=True)), [10, 10])
        self.assertEqual(Order.objects.get(pk=order.pk).status, "cancelled")

    def test_lost_real_commit_acknowledgement_retry_does_not_refund_twice(self):
        order = self.placed()
        real_commit = connection.commit
        def lose_ack():
            real_commit()
            raise OperationalError(2013, "injected lost commit acknowledgement")
        with mock.patch.object(connection, "commit", side_effect=lose_ack) as commit:
            with self.assertRaises(OperationalError):
                self.cancel(order)
            commit.assert_called_once()
        before = Product.objects.get(pk=self.product.pk).stock
        self.assertEqual(Order.objects.get(pk=order.pk).status, "cancelled")
        self.assertFalse(self.cancel(order).changed)
        self.assertEqual(Product.objects.get(pk=self.product.pk).stock, before)
