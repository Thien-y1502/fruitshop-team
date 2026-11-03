import unittest

from django.apps import apps


if not apps.is_installed("orders"):
    raise unittest.SkipTest(
        "Orders is not installed in shared settings. Run orders.tests with "
        "--settings=orders.testing.settings; this skip does not validate Checkout."
    )


from decimal import Decimal
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import TestCase

from cart.models import Cart, CartItem
from catalog.models import Category, Product
from orders.models import Order, OrderItem


class CheckoutTestCase(TestCase):
    """Real persisted models; no fake Order, inventory or authentication app."""

    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user("checkout_owner")
        cls.other = get_user_model().objects.create_user("checkout_other")
        cls.category = Category.objects.create(name="Trái cây", slug="trai-cay")
        cls.product = Product.objects.create(
            category=cls.category, name="Xoài", slug="xoai", price=Decimal("65000.00"), stock=200, is_active=True
        )
        cls.second_product = Product.objects.create(
            category=cls.category, name="Táo", slug="tao", price=Decimal("10000.00"), stock=200, is_active=True
        )

    def make_cart(self, *, actor=None, lines=None):
        cart, _ = Cart.objects.get_or_create(user=actor or self.owner)
        for product, quantity in ([(self.product, 2)] if lines is None else lines):
            CartItem.objects.create(cart=cart, product=product, quantity=quantity)
        return cart

    def make_order(self, *, actor=None, status=Order.Status.PENDING, key=None, unit_price=Decimal("1.00"), quantity=1):
        order = Order.objects.create(
            user=actor or self.owner, checkout_key=uuid4() if key is None else key,
            status=status, total=unit_price * quantity,
        )
        OrderItem.objects.create(
            order=order, product=self.product, product_name=self.product.name,
            product_slug=self.product.slug, unit_price=unit_price, quantity=quantity,
        )
        return order

    def state(self):
        return {
            model._meta.label: list(model.objects.order_by("pk").values())
            for model in (Order, OrderItem, Product, Cart, CartItem)
        }
