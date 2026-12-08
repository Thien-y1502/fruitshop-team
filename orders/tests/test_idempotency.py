"""Persisted user/key replay, independent of later cart or order state."""
import re
from decimal import Decimal
from unittest import mock
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.contrib.auth import get_user_model
from django.test import Client, TransactionTestCase
from django.urls import reverse

from cart.models import Cart, CartItem
from cart.services import add_item
from catalog.models import Category, Product
from orders import services
from orders.models import Order
from orders.tests import CheckoutTestCase


class CheckoutIdempotencyTests(CheckoutTestCase):
    def test_same_key_replays_before_empty_cart_without_any_writes(self):
        self.make_cart()
        key = uuid4()
        first = services.checkout(actor=self.owner, checkout_key=key)
        before = self.state()
        with mock.patch("orders.events.record_order_placed") as event:
            second = services.checkout(actor=self.owner, checkout_key=key)
        self.assertTrue(first.created)
        self.assertFalse(second.created)
        self.assertEqual(first.order_id, second.order_id)
        self.assertEqual(self.state(), before)
        event.assert_not_called()

    def test_replay_leaves_new_cart_contents_untouched(self):
        self.make_cart()
        key = uuid4()
        first = services.checkout(actor=self.owner, checkout_key=key)
        add_item(actor=self.owner, product_id=self.second_product.pk, quantity=3)
        before = self.state()
        second = services.checkout(actor=self.owner, checkout_key=key)
        self.assertEqual(second.order_id, first.order_id)
        self.assertEqual(self.state(), before)

    def test_replay_precedes_pending_cap_even_if_legacy_count_exceeds_five(self):
        self.make_cart()
        key = uuid4()
        first = services.checkout(actor=self.owner, checkout_key=key)
        for _ in range(5):
            self.make_order()
        before = self.state()
        self.assertEqual(services.checkout(actor=self.owner, checkout_key=key).order_id, first.order_id)
        self.assertEqual(self.state(), before)

    def test_replay_does_not_reopen_or_restock_changed_order(self):
        self.make_cart()
        key = uuid4()
        result = services.checkout(actor=self.owner, checkout_key=key)
        # Fixture simulates a later lifecycle service, not an implementation of cancellation.
        Order.objects.filter(pk=result.order_id).update(status="cancelled")
        before = self.state()
        replay = services.checkout(actor=self.owner, checkout_key=key)
        self.assertEqual(replay.order_id, result.order_id)
        self.assertEqual(self.state(), before)

    def test_failed_attempt_does_not_reserve_key(self):
        self.make_cart()
        key = uuid4()
        Product.objects.filter(pk=self.product.pk).update(stock=0)
        with self.assertRaises(ValidationError):
            services.checkout(actor=self.owner, checkout_key=key)
        self.assertFalse(Order.objects.filter(checkout_key=key).exists())
        Product.objects.filter(pk=self.product.pk).update(stock=200)
        result = services.checkout(actor=self.owner, checkout_key=key)
        self.assertTrue(result.created)

    def test_same_key_for_different_users_is_independent(self):
        self.make_cart()
        self.make_cart(actor=self.other, lines=[(self.second_product, 1)])
        key = uuid4()
        first = services.checkout(actor=self.owner, checkout_key=key)
        second = services.checkout(actor=self.other, checkout_key=key)
        self.assertNotEqual(first.order_id, second.order_id)
        self.assertEqual(Order.objects.filter(checkout_key=key).count(), 2)
        self.assertEqual(services.get_receipt(actor=self.other, order_id=second.order_id).total, Decimal("10000.00"))

    def test_new_key_cannot_buy_same_cleared_cart_again(self):
        self.make_cart()
        services.checkout(actor=self.owner, checkout_key=uuid4())
        before = self.state()
        with self.assertRaises(ValidationError):
            services.checkout(actor=self.owner, checkout_key=uuid4())
        self.assertEqual(self.state(), before)

    def test_new_key_after_cart_refill_is_a_new_purchase(self):
        self.make_cart()
        first = services.checkout(actor=self.owner, checkout_key=uuid4())
        add_item(actor=self.owner, product_id=self.second_product.pk, quantity=1)
        second = services.checkout(actor=self.owner, checkout_key=uuid4())
        self.assertTrue(second.created)
        self.assertNotEqual(first.order_id, second.order_id)
        self.assertEqual(CartItem.objects.count(), 0)


class CheckoutLostResponseTests(TransactionTestCase):
    def test_lost_response_after_real_commit_replays_without_consuming_refilled_cart(self):
        owner = get_user_model().objects.create_user("response_owner")
        category = Category.objects.create(name="Trái cây", slug="trai-cay")
        product = Product.objects.create(category=category, name="Xoài", slug="xoai", price="1.00", stock=3, is_active=True)
        cart = Cart.objects.create(user=owner)
        CartItem.objects.create(cart=cart, product=product, quantity=1)
        client = Client()
        client.force_login(owner)
        url = reverse("checkout:place")
        key = str(uuid4())
        review_html = client.get(reverse("checkout:review")).content.decode()
        cart_version = re.search(r'name="cart_version" value="([0-9a-f]{64})"', review_html).group(1)
        # Reverse is called after the service's atomic block has actually committed.
        with mock.patch("orders.checkout_views.reverse", side_effect=RuntimeError("lost response")):
            with self.assertRaises(RuntimeError):
                client.post(url, {"checkout_key": key, "cart_version": cart_version})
        order = Order.objects.get()
        self.assertEqual(Product.objects.get(pk=product.pk).stock, 2)
        add_item(actor=owner, product_id=product.pk, quantity=1)
        before = CartItem.objects.values().get(cart=cart)
        response = client.post(url, {"checkout_key": key})
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response["Location"], reverse("checkout:receipt", args=[order.public_id]))
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(CartItem.objects.values().get(cart=cart), before)
        self.assertEqual(Product.objects.get(pk=product.pk).stock, 2)
