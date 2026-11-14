"""Real MySQL 8.4 transactions only; explicitly include this module in the CLI.

Each worker has its own Django connection. Events/barriers coordinate real row
locks; SQL/lock acquisition is never replaced with mocks or timing sleeps.
Not auto-discovered as test_*.py, and never skipped to claim SQLite coverage.
"""
import threading

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import OperationalError, close_old_connections, connection, connections, transaction
from django.http import Http404
from django.test import TransactionTestCase

from catalog.models import Category, Product
from cart import services
from cart.models import Cart, CartItem


class CartConcurrencyTests(TransactionTestCase):
    timeout = 15

    @classmethod
    def setUpClass(cls):
        if connection.vendor != "mysql":
            raise ImproperlyConfigured("Cart concurrency tests require MySQL 8.4, never SQLite.")
        if connection.mysql_is_mariadb or connection.mysql_version[:2] != (8, 4):
            raise ImproperlyConfigured("Cart concurrency tests require MySQL 8.4.")
        super().setUpClass()

    def setUp(self):
        self.owner = get_user_model().objects.create_user("concurrent_owner")
        self.other = get_user_model().objects.create_user("concurrent_other")
        category = Category.objects.create(name="Trái cây", slug="trai-cay")
        self.product = Product.objects.create(
            category=category, name="Xoài", slug="xoai", price="65000.00", stock=200, is_active=True
        )
        self.second_product = Product.objects.create(
            category=category, name="Táo", slug="tao", price="1.00", stock=200, is_active=True
        )

    def add(self, quantity, *, owner_id=None, product_id=None):
        actor = get_user_model().objects.get(pk=self.owner.pk if owner_id is None else owner_id)
        return services.add_item(
            actor=actor, product_id=self.product.pk if product_id is None else product_id, quantity=quantity
        )

    def _worker(self, results, key, operation):
        close_old_connections()
        try:
            results[key] = ("ok", operation())
        except ValidationError as error:
            results[key] = ("validation", error)
        except Http404 as error:
            results[key] = ("missing", error)
        except Exception as error:
            # Unexpected errors are returned for assertions, never counted as OK.
            results[key] = ("error", error)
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

            worker = threading.Thread(target=self._worker, args=(results, index, run), daemon=True)
            workers.append(worker)
            worker.start()
        for worker in workers:
            worker.join(self.timeout)
            self.assertFalse(worker.is_alive(), "Concurrent operation did not complete")
        self.assertEqual(len(results), len(operations))
        return results

    def ordered(self, first, second, *, product_lock=False, verify_lock=False):
        """Hold the first transaction open until the competing worker starts.

        User lock is the service's shared mutex; product_lock models an inventory
        editor holding only Product. Optional NOWAIT probe verifies a real lock.
        """
        ready = threading.Event()
        release = threading.Event()
        attempted = threading.Event()
        results = {}
        lock_model = Product if product_lock else get_user_model()
        lock_id = self.product.pk if product_lock else self.owner.pk

        def first_transaction():
            with transaction.atomic():
                lock_model.objects.select_for_update().get(pk=lock_id)
                failure = None
                try:
                    value = first()
                except Exception as error:
                    failure = error
                    value = None
                ready.set()
                if not release.wait(self.timeout):
                    raise AssertionError("First transaction release timed out")
                if failure is not None:
                    raise failure
                return value

        def second_transaction():
            attempted.set()
            return second()

        first_worker = threading.Thread(target=self._worker, args=(results, 0, first_transaction), daemon=True)
        second_worker = threading.Thread(target=self._worker, args=(results, 1, second_transaction), daemon=True)
        first_worker.start()
        try:
            self.assertTrue(ready.wait(self.timeout), f"First worker did not acquire lock: {results}")
            if verify_lock:
                with self.assertRaises(OperationalError), transaction.atomic():
                    lock_model.objects.select_for_update(nowait=True).get(pk=lock_id)
            second_worker.start()
            self.assertTrue(attempted.wait(self.timeout), "Second worker did not start")
        finally:
            release.set()
            first_worker.join(self.timeout)
            if second_worker.ident is not None:
                second_worker.join(self.timeout)
        self.assertFalse(first_worker.is_alive())
        self.assertFalse(second_worker.is_alive())
        self.assertEqual(len(results), 2, results)
        return results

    def assert_all_ok(self, results):
        self.assertTrue(all(status == "ok" for status, _ in results.values()), results)

    def test_concurrent_first_adds_create_one_cart_with_two_products(self):
        results = self.parallel(lambda: self.add(3), lambda: self.add(4, product_id=self.second_product.pk))
        self.assert_all_ok(results)
        self.assertEqual(Cart.objects.filter(user=self.owner).count(), 1)
        self.assertEqual(CartItem.objects.count(), 2)

    def test_concurrent_same_product_adds_do_not_lose_increments(self):
        results = self.parallel(lambda: self.add(3), lambda: self.add(4))
        self.assert_all_ok(results)
        self.assertEqual(Cart.objects.count(), 1)
        self.assertEqual(CartItem.objects.get().quantity, 7)

    def test_concurrent_adds_cannot_cross_quantity_cap(self):
        self.add(99)
        results = self.parallel(lambda: self.add(1), lambda: self.add(1))
        self.assertEqual(sorted(status for status, _ in results.values()), ["ok", "validation"], results)
        self.assertEqual(CartItem.objects.get().quantity, 100)

    def test_serialized_absolute_updates_last_write_wins(self):
        item = self.add(1)
        results = self.ordered(
            lambda: services.set_quantity(actor=self.owner, item_id=item.pk, quantity=3),
            lambda: services.set_quantity(actor=self.owner, item_id=item.pk, quantity=5),
            verify_lock=True,
        )
        self.assert_all_ok(results)
        self.assertEqual(CartItem.objects.get(pk=item.pk).quantity, 5)

    def test_add_then_remove_leaves_no_item(self):
        item = self.add(2)
        results = self.ordered(
            lambda: self.add(1), lambda: services.remove_item(actor=self.owner, item_id=item.pk)
        )
        self.assert_all_ok(results)
        self.assertEqual(CartItem.objects.count(), 0)

    def test_remove_then_add_recreates_one_item_with_new_identity(self):
        item = self.add(2)
        old_id = item.pk
        results = self.ordered(
            lambda: services.remove_item(actor=self.owner, item_id=old_id), lambda: self.add(1)
        )
        self.assert_all_ok(results)
        new_item = CartItem.objects.get()
        self.assertNotEqual(new_item.pk, old_id)
        self.assertEqual(new_item.quantity, 1)

    def test_remove_then_update_returns_404_without_recreation(self):
        item = self.add(2)
        results = self.ordered(
            lambda: services.remove_item(actor=self.owner, item_id=item.pk),
            lambda: services.set_quantity(actor=self.owner, item_id=item.pk, quantity=1),
        )
        self.assertEqual(results[0][0], "ok", results)
        self.assertEqual(results[1][0], "missing", results)
        self.assertEqual(CartItem.objects.count(), 0)

    def test_update_then_remove_leaves_no_item(self):
        item = self.add(2)
        results = self.ordered(
            lambda: services.set_quantity(actor=self.owner, item_id=item.pk, quantity=3),
            lambda: services.remove_item(actor=self.owner, item_id=item.pk),
        )
        self.assert_all_ok(results)
        self.assertEqual(CartItem.objects.count(), 0)

    def test_concurrent_inventory_reduction_is_seen_before_add(self):
        results = self.ordered(
            lambda: Product.objects.filter(pk=self.product.pk).update(stock=0, is_active=False),
            lambda: self.add(1), product_lock=True, verify_lock=True,
        )
        self.assertEqual(results[0][0], "ok", results)
        self.assertEqual(results[1][0], "validation", results)
        self.assertEqual(Cart.objects.count(), 0)
        self.assertEqual(CartItem.objects.count(), 0)

    def test_inventory_change_after_cart_commit_keeps_item_with_warning(self):
        item = self.add(5)
        before = Cart.objects.values().get(pk=item.cart_id)
        Product.objects.filter(pk=self.product.pk).update(stock=2)
        snapshot = services.get_cart_snapshot(actor=self.owner)
        self.assertEqual(snapshot.items[0].quantity, 5)
        self.assertEqual(snapshot.items[0].issues, ("insufficient_stock",))
        self.assertEqual(Cart.objects.values().get(pk=item.cart_id), before)

    def test_two_users_do_not_share_quantities_or_reserve_stock(self):
        Product.objects.filter(pk=self.product.pk).update(stock=5)
        results = self.parallel(lambda: self.add(4), lambda: self.add(4, owner_id=self.other.pk))
        self.assert_all_ok(results)
        self.assertEqual(Cart.objects.count(), 2)
        self.assertEqual(list(CartItem.objects.values_list("quantity", flat=True)), [4, 4])
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 5)

    def test_rollback_releases_locks_and_only_competing_mutation_survives(self):
        def fail_after_add():
            self.add(2)
            raise RuntimeError("Rollback first request")

        results = self.ordered(fail_after_add, lambda: self.add(3))
        self.assertEqual(results[0][0], "error", results)
        self.assertIsInstance(results[0][1], RuntimeError)
        self.assertEqual(results[1][0], "ok", results)
        item = CartItem.objects.get()
        self.assertEqual(item.quantity, 3)
        self.assertEqual(Cart.objects.count(), 1)
        self.assertGreaterEqual(item.cart.updated_at, item.created_at)
