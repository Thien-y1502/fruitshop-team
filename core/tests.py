from decimal import Decimal

from django.test import TestCase
from django.test import Client, RequestFactory, override_settings
from django.urls import reverse
from django.views import defaults

from catalog.models import Category, Product


class SmokeTests(TestCase):
    def test_home_page(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Vườn Quả Việt")
        self.assertNotContains(response, "Secure Fruit Shop")
        self.assertNotContains(response, "Đồ án An toàn ứng dụng Web và CSDL")

    def test_home_page_displays_categories_and_featured_products(self):
        cat = Category.objects.create(name="Trái cây đặc sản", slug="dac-san")
        Product.objects.create(
            category=cat,
            name="Xoài Cát",
            slug="xoai",
            description="Xoài chín cây",
            price=Decimal("65000.00"),
            stock=10,
            is_active=True,
        )
        Product.objects.create(
            category=cat,
            name="Hết hàng",
            slug="het-hang",
            price=Decimal("50000.00"),
            stock=0,
            is_active=True,
        )
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Trái cây đặc sản")
        self.assertContains(response, "Xoài Cát")
        self.assertContains(response, "/static/images/products/xoai.webp")
        self.assertNotContains(response, "Hết hàng")

    def test_health(self):
        self.assertEqual(self.client.get("/healthz").json(), {"status": "ok"})


@override_settings(DEBUG=False)
class TV4ErrorPageTests(TestCase):

    def test_custom_404(self):
        response = self.client.get("/trang-khong-ton-tai/")
        self.assertEqual(response.status_code, 404)
        self.assertContains(
            response, "Không tìm thấy trang", status_code=404
        )
        self.assertNotIn(b"Traceback", response.content)

    def test_custom_400(self):
        request = RequestFactory().get("/")
        response = defaults.bad_request(
            request, Exception("Invalid request")
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("Yêu cầu không hợp lệ", response.content.decode())

    def test_custom_403(self):
        request = RequestFactory().get("/")
        response = defaults.permission_denied(
            request, Exception("Permission denied")
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn("Truy cập bị từ chối", response.content.decode())

    def test_custom_500(self):
        request = RequestFactory().get("/")
        response = defaults.server_error(request)
        self.assertEqual(response.status_code, 500)
        self.assertIn("Lỗi hệ thống", response.content.decode())

    def test_csrf_missing_token(self):
        client = Client(enforce_csrf_checks=True)
        response = client.post(
            reverse("accounts:login"),
            {"username": "test", "password": "test"},
        )
        self.assertEqual(response.status_code, 403)
        self.assertContains(
            response,
            "Không thể xác minh yêu cầu",
            status_code=403,
        )