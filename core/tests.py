from django.test import TestCase
from django.test import Client, RequestFactory, override_settings
from django.urls import reverse
from django.views import defaults


class SmokeTests(TestCase):
    def test_home_page(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Secure Fruit Shop")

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