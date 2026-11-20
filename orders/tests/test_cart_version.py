"""FR-05 (review 20/11, TV3 item done by TV5): the order uses exactly the prices the customer reviewed."""
import re
from decimal import Decimal

from django.urls import reverse

from catalog.models import Product
from orders.models import Order
from orders.tests import CheckoutTestCase


class CartVersionTests(CheckoutTestCase):
    def setUp(self):
        self.make_cart()
        self.client.force_login(self.owner)

    def reviewed_form(self):
        html = self.client.get(reverse("checkout:review")).content.decode()
        key = re.search(r'name="checkout_key" value="([^"]+)"', html).group(1)
        version = re.search(r'name="cart_version" value="([0-9a-f]{64})"', html).group(1)
        return {"checkout_key": key, "cart_version": version}

    def test_unchanged_cart_is_placed(self):
        response = self.client.post(reverse("checkout:place"), self.reviewed_form())
        self.assertEqual(response.status_code, 303)
        self.assertEqual(Order.objects.get(user=self.owner).total, Decimal("130000.00"))

    def test_price_change_after_review_is_refused_without_writes(self):
        data = self.reviewed_form()
        Product.objects.filter(pk=self.product.pk).update(price=Decimal("99000.00"))
        before = self.state()
        response = self.client.post(reverse("checkout:place"), data)
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "đã thay đổi", status_code=400)
        self.assertEqual(self.state(), before)
        # After reviewing again the customer can order at the new price.
        response = self.client.post(reverse("checkout:place"), self.reviewed_form())
        self.assertEqual(response.status_code, 303)
        self.assertEqual(Order.objects.get(user=self.owner).total, Decimal("198000.00"))

    def test_forged_version_is_rejected(self):
        data = self.reviewed_form()
        data["cart_version"] = "not-a-hash"
        self.assertEqual(self.client.post(reverse("checkout:place"), data).status_code, 400)
        self.assertFalse(Order.objects.exists())
