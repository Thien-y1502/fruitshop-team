from dataclasses import asdict
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.utils import timezone

from orders import services
from orders.models import Order
from . import LifecycleTestCase


class OrdersReadTests(LifecycleTestCase):
    def test_empty_first_page_does_not_write(self):
        before = self.state()
        page = services.list_orders(actor=self.owner)
        self.assertEqual(page.number, 1)
        self.assertEqual(list(page), [])
        self.assertEqual(self.state(), before)

    def test_fixed_page_size_stable_ties_and_projection(self):
        orders = [self.make_order(status="completed") for _ in range(23)]
        Order.objects.all().update(created_at=timezone.now() - timedelta(days=1))
        self.make_order(actor=self.other)
        page = services.list_orders(actor=self.owner)
        self.assertEqual([row.order_id for row in page], [order.pk for order in reversed(orders)][0:20])
        self.assertEqual(len(page), 20)
        self.assertEqual(len(services.list_orders(actor=self.owner, page="2")), 3)
        self.assertNotIn("checkout_key", asdict(page[0]))
        self.assertNotIn("user", asdict(page[0]))

    def test_bad_pages_are_404(self):
        for page in (0, -1, True, 1.5, "", "01", " 1", "1e0", "１", "1 OR 1=1", "9" * 100, 2**63, 2):
            with self.subTest(page=page), self.assertRaises(Http404):
                services.list_orders(actor=self.owner, page=page)

    def test_ownership_for_list_and_existing_receipt(self):
        order = self.placed()
        self.assertEqual(list(services.list_orders(actor=self.other)), [])
        with self.assertRaises(Http404):
            services.get_receipt(actor=self.other, order_id=order.pk)

    def test_receipt_snapshot_survives_catalog_changes(self):
        order = self.placed()
        before = services.get_receipt(actor=self.owner, order_id=order.pk)
        from catalog.models import Product
        Product.objects.filter(pk=self.product.pk).update(name="Tên mới", price=1, is_active=False)
        self.transition(order)
        after = services.get_receipt(actor=self.owner, order_id=order.pk)
        self.assertEqual(after.items, before.items)
        self.assertEqual(after.total, before.total)
        self.assertEqual(after.status, "confirmed")

    def test_anonymous_and_stale_inactive_actor_cannot_read(self):
        from django.contrib.auth import get_user_model
        get_user_model().objects.filter(pk=self.owner.pk).update(is_active=False)
        for actor in (self.owner, AnonymousUser()):
            with self.subTest(actor=actor), self.assertRaises(PermissionDenied):
                services.list_orders(actor=actor)

    def test_bad_receipt_id_is_validated_before_object_query(self):
        with mock.patch.object(Order.objects, "filter", side_effect=AssertionError("Invalid ID queried")):
            for value in (0, -1, True, "x", "9" * 100, 2**63):
                with self.subTest(value=value), self.assertRaises(Http404):
                    services.get_receipt(actor=self.owner, order_id=value)
