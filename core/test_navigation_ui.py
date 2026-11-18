from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


class StorefrontNavigationTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.customer = get_user_model().objects.create_user(
            username="nav_customer",
            password="NavTestStrong123!",
        )

    def test_guest_home_has_navigation_links(self):
        response = self.client.get(reverse("home"))

        self.assertEqual(response.status_code, 200)

        for name in (
            "catalog:list",
            "cart:detail",
            "orders:list",
            "accounts:login",
            "accounts:register",
        ):
            with self.subTest(name=name):
                self.assertContains(
                    response,
                    f'href="{reverse(name)}"',
                )

        self.assertNotContains(
            response, "Đang hoàn thiện"
        )
        self.assertNotContains(
            response, "Đang tích hợp"
        )

    def test_catalog_accessible_without_login(self):
        response = self.client.get(
            reverse("catalog:list")
        )
        self.assertEqual(response.status_code, 200)

    def test_authenticated_menu_has_shop_links(self):
        self.client.force_login(self.customer)

        response = self.client.get(reverse("home"))

        for name in (
            "catalog:list",
            "cart:detail",
            "orders:list",
            "accounts:dashboard",
        ):
            with self.subTest(name=name):
                self.assertContains(
                    response,
                    f'href="{reverse(name)}"',
                )

        self.assertContains(
            response,
            f'action="{reverse("accounts:logout")}"',
        )

    def test_dashboard_links_to_shop_and_security(self):
        self.client.force_login(self.customer)

        response = self.client.get(
            reverse("accounts:dashboard")
        )

        self.assertEqual(response.status_code, 200)

        for name in (
            "catalog:list",
            "cart:detail",
            "orders:list",
            "accounts:password_change",
        ):
            with self.subTest(name=name):
                self.assertContains(
                    response,
                    f'href="{reverse(name)}"',
                )

        self.assertContains(
            response, "Nhật ký bảo mật"
        )

    def test_guest_cart_redirects_to_login(self):
        cart_url = reverse("cart:detail")

        response = self.client.get(cart_url)

        self.assertEqual(response.status_code, 302)

        redirect_url = urlsplit(response["Location"])

        self.assertEqual(
            redirect_url.path,
            reverse("accounts:login"),
        )
        self.assertEqual(
            parse_qs(redirect_url.query).get("next"),
            [cart_url],
        )

    def test_guest_orders_redirects_to_login(self):
        orders_url = reverse("orders:list")

        response = self.client.get(orders_url)

        self.assertEqual(response.status_code, 302)

        redirect_url = urlsplit(response["Location"])

        self.assertEqual(
            redirect_url.path,
            reverse("accounts:login"),
        )
        self.assertEqual(
            parse_qs(redirect_url.query).get("next"),
            [orders_url],
        )