"""Review 20/11 (TV4 items, done by TV5): brand footer, safe methods, error pages, messages, HTTPS."""
import os
from unittest import mock

from django.contrib.auth import get_user_model
from django.template.loader import render_to_string
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

SAFE_ONLY = ("/", "/healthz")


class BrandFooterTests(TestCase):
    def test_home_hides_commit_hash_and_project_footer(self):
        with mock.patch.dict(os.environ, {"APP_VERSION": "abc1234"}):
            response = self.client.get("/")
        self.assertContains(response, "Vườn Quả Việt")
        self.assertNotContains(response, "abc1234")
        self.assertNotContains(response, "version-info")
        self.assertNotContains(response, "Phiên bản:")
        self.assertNotContains(response, "Đồ án An toàn ứng dụng Web và CSDL")
        self.assertNotContains(response, "Secure Fruit Shop")

    def test_unsafe_version_env_value_is_never_rendered(self):
        with mock.patch.dict(os.environ, {"APP_VERSION": "<script>x</script>"}):
            response = self.client.get("/")
        self.assertNotContains(response, "<script>x")
        self.assertNotContains(response, "<code>dev</code>", html=False)

    def test_request_limit_error_uses_clean_brand_footer(self):
        html = render_to_string(
            "request_limit_error.html",
            {"error_code": 413, "title": "Quá lớn", "description": "Vượt giới hạn."},
        )
        self.assertIn("Vườn Quả Việt", html)
        self.assertNotIn("Secure Fruit Shop", html)
        self.assertNotIn("Đồ án", html)


class SafeMethodTests(TestCase):
    def test_home_and_health_refuse_other_methods(self):
        for path in SAFE_ONLY:
            for method in ("post", "put", "delete", "options", "trace"):
                with self.subTest(path=path, method=method):
                    response = getattr(self.client, method)(path)
                    self.assertEqual(response.status_code, 405)

    def test_home_and_health_allow_get_and_head(self):
        for path in SAFE_ONLY:
            self.assertEqual(self.client.get(path).status_code, 200)
            self.assertEqual(self.client.head(path).status_code, 200)


class ErrorPageTests(TestCase):
    def test_overlong_search_uses_custom_400_page(self):
        response = self.client.get(reverse("catalog:list"), {"q": "a" * 101})
        self.assertEqual(response.status_code, 400)
        self.assertTemplateUsed(response, "400.html")
        self.assertIn("text/html", response["Content-Type"])

    def test_404_does_not_list_urls_or_admin_path(self):
        from django.conf import settings

        response = self.client.get("/khong-co-trang-nay/")
        self.assertEqual(response.status_code, 404)
        for text in ("Using the URLconf", "urlpatterns", settings.ADMIN_URL, "Traceback"):
            self.assertNotContains(response, text, status_code=404)


class MessageStyleTests(TestCase):
    def test_login_error_is_announced_as_alert(self):
        response = self.client.post(reverse("accounts:login"), {"username": "x", "password": "y"})
        self.assertContains(response, "site-message-error")
        self.assertContains(response, 'role="alert"')

    def test_success_message_is_status(self):
        user = get_user_model().objects.create_user("logoutuser", password="G00dPassphrase2026!")
        self.client.force_login(user)
        response = self.client.post(reverse("accounts:logout"), follow=True)
        self.assertContains(response, 'role="status"')


@override_settings(SECURE_SSL_REDIRECT=True, SECURE_REDIRECT_EXEMPT=[r"^healthz$"],
                   SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"))
class HttpsRedirectTests(TestCase):
    def test_plain_http_redirects_to_https(self):
        response = self.client.get("/", HTTP_X_FORWARDED_PROTO="http")
        self.assertEqual(response.status_code, 301)
        self.assertTrue(response["Location"].startswith("https://"))

    def test_health_probe_is_not_redirected(self):
        self.assertEqual(self.client.get("/healthz").status_code, 200)

    def test_https_request_is_served(self):
        self.assertEqual(self.client.get("/", HTTP_X_FORWARDED_PROTO="https").status_code, 200)


class ServerHeaderTests(SimpleTestCase):
    def test_gunicorn_does_not_announce_its_version(self):
        import gunicorn

        self.assertEqual(gunicorn.SERVER, "gunicorn")
