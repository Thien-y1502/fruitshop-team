"""Only absent-app discovery may skip; independent Cart tests must really run."""
import unittest

from django.apps import apps


if not apps.is_installed("cart"):
    raise unittest.SkipTest(
        "Cart is not installed in shared settings. Run cart.tests with "
        "--settings=cart.testing.settings; this skip does not validate Cart."
    )


from django.contrib.auth import get_user_model
from django.test import TestCase

from catalog.models import Category, Product
from cart.models import Cart, CartItem


class CartTestCase(TestCase):
    """Real Django users/products; no account or inventory service substitutes."""

    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user("cart_owner")
        cls.other = get_user_model().objects.create_user("cart_other")
        cls.category = Category.objects.create(name="Trái cây", slug="trai-cay")
        cls.product = Product.objects.create(
            category=cls.category, name="Xoài", slug="xoai", price="65000.00",
            stock=200, is_active=True,
        )

    def make_item(self, *, actor=None, product=None, quantity=3):
        cart, _ = Cart.objects.get_or_create(user=actor or self.owner)
        return CartItem.objects.create(cart=cart, product=product or self.product, quantity=quantity)
