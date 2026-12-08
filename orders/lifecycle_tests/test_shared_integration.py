"""Run only against TV4's real shared settings/URLConf/templates after handoff."""
import re
from django.test import Client
from django.urls import reverse
from orders.lifecycle_tests import LifecycleTestCase
from orders.models import Order


class SharedCommerceTests(LifecycleTestCase):
    def test_customer_navigation_and_checkout_cancel(self):
        self.client.force_login(self.owner)  # HTTP adapter test; not authentication acceptance.
        self.assertEqual(self.client.get(reverse("cart:detail")).status_code, 200)
        self.assertEqual(self.client.post(reverse("cart:add"), {
            "product_id": self.product.pk, "quantity": 2,
        }).status_code, 302)
        review = self.client.get(reverse("checkout:review"))
        self.assertEqual(review.status_code, 200)
        html = review.content.decode()
        key = re.search(r'name="checkout_key" value="([^"]+)"', html).group(1)
        version = re.search(r'name="cart_version" value="([0-9a-f]{64})"', html).group(1)
        response = self.client.post(reverse("checkout:place"), {"checkout_key": key, "cart_version": version})
        self.assertEqual(response.status_code, 303)
        order = Order.objects.get(user=self.owner)
        for name in ("checkout:receipt", "orders:detail"):
            self.assertEqual(self.client.get(reverse(name, args=[order.public_id])).status_code, 200)
            self.assertEqual(self.client.get(reverse(name, args=[order.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("orders:list")).status_code, 200)
        self.assertEqual(self.client.post(reverse("orders:cancel", args=[order.public_id])).status_code, 303)
        self.assertEqual(self.client.post(reverse("orders:cancel", args=[order.pk])).status_code, 404)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 200)

    def test_real_templates_keep_csrf_and_error_navigation(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        for name in ("cart:detail", "checkout:review"):
            response = client.get(reverse(name))
            self.assertContains(response, "csrfmiddlewaretoken")
        self.assertEqual(client.post(reverse("cart:add"), {"product_id": self.product.pk, "quantity": 1}).status_code, 403)
        self.assertEqual(client.get(reverse("orders:detail", args=[2**63])).status_code, 404)
