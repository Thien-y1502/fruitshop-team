from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from catalog.models import Category, Product
from cart.models import CartItem


class CartUITests(TestCase):

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()

        cls.user = User.objects.create_user(
            username="cart_user_a",
            password="StrongTestPass123!",
        )
        cls.other_user = User.objects.create_user(
            username="cart_user_b",
            password="StrongTestPass456!",
        )

        cls.category = Category.objects.create(
            name="Trái cây trong nước",
            slug="trong-nuoc",
        )

        cls.product = Product.objects.create(
            category=cls.category,
            name="Xoài",
            slug="xoai",
            price=Decimal("65000.00"),
            stock=10,
            is_active=True,
        )

    def setUp(self):
        self.client.force_login(self.user)

    def add_product(self, quantity=2):
        return self.client.post(
            reverse("cart:add"),
            {
                "product_id": self.product.pk,
                "quantity": quantity,
            },
        )

    def test_empty_cart_page(self):
        response = self.client.get(reverse("cart:detail"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Giỏ hàng của bạn đang trống.",
        )

    def test_add_product(self):
        response = self.add_product(2)

        self.assertEqual(response.status_code, 302)

        item = CartItem.objects.get(
            cart__user=self.user,
        )
        self.assertEqual(item.quantity, 2)

        page = self.client.get(reverse("cart:detail"))
        self.assertContains(page, "130.000 ₫")
        self.assertContains(page, "Vườn Quả Việt")
        self.assertContains(page, str(item.public_id))
        self.assertNotContains(page, "cart-quick-add")

    def test_update_quantity(self):
        self.add_product(2)

        item = CartItem.objects.get(
            cart__user=self.user,
        )

        self.assertEqual(
            self.client.post(
                reverse("cart:update", args=[item.pk]),
                {"quantity": 3},
            ).status_code,
            404,
        )

        response = self.client.post(
            reverse("cart:update", args=[item.public_id]),
            {"quantity": 3},
        )

        self.assertEqual(response.status_code, 302)

        item.refresh_from_db()
        self.assertEqual(item.quantity, 3)

        page = self.client.get(reverse("cart:detail"))
        self.assertContains(page, "195.000 ₫")

    def test_remove_product(self):
        self.add_product(2)

        item = CartItem.objects.get(
            cart__user=self.user,
        )

        response = self.client.post(
            reverse("cart:remove", args=[item.public_id]),
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(
            CartItem.objects.filter(pk=item.pk).exists()
        )

    def test_reject_quantity_above_stock(self):
        response = self.add_product(11)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(CartItem.objects.count(), 0)

    def test_mutations_require_post(self):
        self.add_product(1)
        item = CartItem.objects.get(cart__user=self.user)

        urls = [
            reverse("cart:add"),
            reverse("cart:update", args=[item.public_id]),
            reverse("cart:remove", args=[item.public_id]),
        ]

        for url in urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 405)

    def test_post_without_csrf_is_rejected(self):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)

        response = csrf_client.post(
            reverse("cart:add"),
            {
                "product_id": self.product.pk,
                "quantity": 1,
            },
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(CartItem.objects.count(), 0)

    def test_other_user_cannot_modify_cart_item(self):
        self.add_product(2)

        item = CartItem.objects.get(
            cart__user=self.user,
        )

        other_client = Client()
        other_client.force_login(self.other_user)

        response_update = other_client.post(
            reverse("cart:update", args=[item.public_id]),
            {"quantity": 3},
        )

        response_remove = other_client.post(
            reverse("cart:remove", args=[item.public_id]),
        )

        self.assertEqual(response_update.status_code, 404)
        self.assertEqual(response_remove.status_code, 404)

        item.refresh_from_db()
        self.assertEqual(item.quantity, 2)