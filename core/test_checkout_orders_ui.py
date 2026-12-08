import re
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import DatabaseError
from django.template.loader import render_to_string
from django.test import Client, TestCase
from django.urls import reverse

from catalog.models import Category, Product
from cart.models import CartItem
from orders.models import Order
from orders.services import CheckoutBusyError


class CheckoutOrdersUITests(TestCase):

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()

        cls.owner = User.objects.create_user(
            username="checkout_ui_owner",
            password="StrongTestPass123!",
        )
        cls.other = User.objects.create_user(
            username="checkout_ui_other",
            password="StrongTestPass456!",
        )

        cls.category = Category.objects.create(
            name="Trái cây trong nước",
            slug="checkout-trong-nuoc",
        )

        cls.product = Product.objects.create(
            category=cls.category,
            name="Xoài",
            slug="checkout-xoai",
            price=Decimal("65000.00"),
            stock=10,
            is_active=True,
        )

    def setUp(self):
        self.client.force_login(self.owner)

    def add_to_cart(self):
        response = self.client.post(
            reverse("cart:add"),
            {
                "product_id": self.product.pk,
                "quantity": 2,
            },
        )
        self.assertEqual(response.status_code, 302)

    def place_order(self, key=None):
        review = self.client.get(reverse("checkout:review"))
        self.assertEqual(review.status_code, 200)
        html = review.content.decode()
        key = key or re.search(r'name="checkout_key" value="([^"]+)"', html).group(1)
        version = re.search(r'name="cart_version" value="([0-9a-f]{64})"', html).group(1)

        response = self.client.post(
            reverse("checkout:place"),
            {"checkout_key": key, "cart_version": version},
        )

        self.assertEqual(response.status_code, 303)

        order = Order.objects.get(user=self.owner)
        return key, order, response

    def test_checkout_review_uses_real_template(self):
        self.add_to_cart()

        response = self.client.get(
            reverse("checkout:review")
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Xoài")
        self.assertContains(response, "130.000 ₫")
        self.assertContains(
            response, 'name="checkout_key"'
        )
        self.assertContains(
            response, "Xác nhận đặt hàng"
        )

    def test_successful_checkout_and_receipt(self):
        self.add_to_cart()
        key, order, response = self.place_order()

        self.assertEqual(
            response["Location"],
            reverse("checkout:receipt", args=[order.public_id]),
        )
        self.assertEqual(
            order.total, Decimal("130000.00")
        )

        self.assertFalse(
            CartItem.objects.filter(
                cart__user=self.owner
            ).exists()
        )

        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 8)

        receipt = self.client.get(response["Location"])

        self.assertContains(receipt, "Xoài")
        self.assertContains(receipt, "130.000 ₫")
        self.assertContains(receipt, order.public_code)
        self.assertContains(receipt, 'data-order-total="130000.00"')
        self.assertContains(receipt, "Vườn Quả Việt")
        self.assertNotContains(receipt, key)
        self.assertNotContains(
            receipt, "checkout_key"
        )
        self.assertEqual(
            self.client.get(reverse("checkout:receipt", args=[order.pk])).status_code,
            404,
        )

    def test_replay_same_key_does_not_duplicate(self):
        self.add_to_cart()
        key, order, first = self.place_order()

        second = self.client.post(
            reverse("checkout:place"),
            {"checkout_key": key},
        )

        self.assertEqual(second.status_code, 303)
        self.assertEqual(
            second["Location"], first["Location"]
        )

        self.assertEqual(
            Order.objects.filter(user=self.owner).count(),
            1,
        )

        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 8)

    def test_invalid_checkout_key_returns_400(self):
        self.add_to_cart()

        response = self.client.post(
            reverse("checkout:place"),
            {"checkout_key": "invalid-key"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(Order.objects.count(), 0)
        self.assertTrue(
            response.context["form"].errors
        )

    def test_checkout_post_requires_csrf(self):
        self.add_to_cart()

        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.owner)

        response = csrf_client.post(
            reverse("checkout:place"),
            {"checkout_key": str(uuid4())},
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(Order.objects.count(), 0)

    def test_checkout_place_rejects_get(self):
        response = self.client.get(
            reverse("checkout:place")
        )

        self.assertEqual(response.status_code, 405)

    def test_409_preserves_checkout_key(self):
        self.add_to_cart()
        key = str(uuid4())

        with patch(
            "orders.checkout_views.services.checkout",
            side_effect=CheckoutBusyError(
                "Checkout đang bận."
            ),
        ):
            response = self.client.post(
                reverse("checkout:place"),
                {"checkout_key": key},
            )

        self.assertContains(
            response, key, status_code=409
        )
        self.assertContains(
            response,
            "Checkout đang bận.",
            status_code=409,
        )
        self.assertIsNone(response.context["snapshot"])

    def test_503_preserves_key_without_leaking_error(self):
        self.add_to_cart()
        key = str(uuid4())

        with patch(
            "orders.checkout_views.services.checkout",
            side_effect=DatabaseError(
                "internal database failure"
            ),
        ):
            response = self.client.post(
                reverse("checkout:place"),
                {"checkout_key": key},
            )

        self.assertContains(
            response, key, status_code=503
        )
        self.assertNotContains(
            response,
            "internal database failure",
            status_code=503,
        )
        self.assertIsNone(response.context["snapshot"])

    def test_other_user_cannot_access_order(self):
        self.add_to_cart()
        _, order, _ = self.place_order()

        other_client = Client()
        other_client.force_login(self.other)

        protected_urls = [
            reverse(
                "checkout:receipt", args=[order.public_id]
            ),
            reverse(
                "orders:detail", args=[order.public_id]
            ),
        ]

        for url in protected_urls:
            with self.subTest(url=url):
                response = other_client.get(url)
                self.assertEqual(response.status_code, 404)

        response = other_client.post(
            reverse("orders:cancel", args=[order.public_id])
        )
        self.assertEqual(response.status_code, 404)

        order.refresh_from_db()
        self.assertEqual(order.status, "pending")

    def test_cancel_twice_refunds_only_once(self):
        self.add_to_cart()
        _, order, _ = self.place_order()

        cancel_url = reverse(
            "orders:cancel", args=[order.public_id]
        )

        first = self.client.post(cancel_url)
        second = self.client.post(cancel_url)

        self.assertEqual(first.status_code, 303)
        self.assertEqual(second.status_code, 303)
        self.assertEqual(
            first["Location"],
            reverse("orders:detail", args=[order.public_id]),
        )

        order.refresh_from_db()
        self.product.refresh_from_db()

        self.assertEqual(order.status, "cancelled")
        self.assertEqual(self.product.stock, 10)

        detail = self.client.get(
            reverse("orders:detail", args=[order.public_id])
        )

        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, order.public_code)
        self.assertContains(detail, "Vườn Quả Việt")
        self.assertNotContains(
            detail, 'class="order-cancel-button"'
        )

        order_list = self.client.get(reverse("orders:list"))
        self.assertEqual(order_list.status_code, 200)
        self.assertContains(order_list, order.public_code)
        self.assertContains(order_list, str(order.public_id))
        self.assertContains(order_list, "Vườn Quả Việt")
        self.assertNotContains(order_list, str(order.checkout_key))

    def test_receipt_keeps_original_price_and_name(self):
        self.add_to_cart()
        _, order, _ = self.place_order()

        self.product.name = "Tên sản phẩm mới"
        self.product.price = Decimal("99000.00")
        self.product.save(
            update_fields=["name", "price"]
        )

        response = self.client.get(
            reverse(
                "checkout:receipt", args=[order.public_id]
            )
        )

        self.assertContains(response, "Xoài")
        self.assertContains(response, "65.000 ₫")
        self.assertNotContains(
            response, "Tên sản phẩm mới"
        )
        self.assertNotContains(
            response, "99.000 ₫"
        )

    def test_order_error_template_escapes_messages(self):
        html = render_to_string(
            "orders/error.html",
            {
                "error": [
                    "Lỗi thử nghiệm",
                    "<script>alert(1)</script>",
                ]
            },
        )

        self.assertIn("Lỗi thử nghiệm", html)
        self.assertIn(
            "&lt;script&gt;alert(1)&lt;/script&gt;",
            html,
        )
        self.assertNotIn(
            "<script>alert(1)</script>",
            html,
        )