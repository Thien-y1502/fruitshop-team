from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils.html import escape
from wsgiref.headers import Headers
from core.security_headers import add_static_security_headers
from django.test import override_settings

class TV4WebSecurityTests(TestCase):
    def test_login_without_csrf_token(self):
        client = Client(enforce_csrf_checks=True)

        response = client.post(
            reverse("accounts:login"),
            {
                "username": "test",
                "password": "TestPassword123!"
            }
        )
        self.assertEqual(response.status_code, 403)

    def test_register_without_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        response = client.post(
            reverse("accounts:register"),
            {
                "username": "testuser",
                "password1": "TestPassword123!",
                "password2": "TestPassword123!"
            }
        )
        self.assertEqual(response.status_code, 403)

    def test_logout_without_csrf_token(self):
        user = get_user_model().objects.create_user(
            username="securitytester",
            password="StrongTestPassword123!"
        )
        client = Client(enforce_csrf_checks=True)
        client.force_login(user)
        response = client.post(
            reverse("accounts:logout")
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn("_auth_user_id", client.session)

    def test_logout_get_method_not_allowed(self):
        response = self.client.get(
            reverse("accounts:logout")
        )
        self.assertEqual(response.status_code, 405)

    def test_login_with_valid_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        url = reverse("accounts:login")
        page = client.get(url)
        self.assertEqual(page.status_code, 200)
        token = client.cookies["csrftoken"].value
        response = client.post(
            url,
            {
                "username": "nonexistent",
                "password": "WrongPassword123!",
                "csrfmiddlewaretoken": token,
            }
        )
        # Credentials are invalid, but CSRF validation passed.
        self.assertEqual(response.status_code, 200)

    def test_xss_payload_is_escaped_in_login(self):
        payload = "<script>alert(1)</script>"
        response = self.client.post(
            reverse("accounts:login"),
            {
                "username": payload,
                "password": "WrongPassword123!"
            }
        )
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        # The script must not appear as executable markup.
        self.assertNotIn(payload, body)
        self.assertIn(str(escape(payload)), body)

    def test_account_pages_without_inline_css(self):
        pages = [
            "accounts:login",
            "accounts:register",
        ]
        for page in pages:
            with self.subTest(page=page):
                response = self.client.get(reverse(page))
                self.assertEqual(response.status_code, 200)
                body = response.content.decode().lower()
                self.assertNotIn("<style", body)
                self.assertNotIn(" style=", body)
                self.assertNotIn("<script", body)

class TV4SecurityHeadersTests(TestCase):
    def test_dynamic_security_headers(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["X-Frame-Options"], "DENY"
        )
        self.assertEqual(
            response["X-Content-Type-Options"], "nosniff"
        )
        self.assertEqual(
            response["Cross-Origin-Embedder-Policy"],
            "require-corp"
        )
        self.assertEqual(
            response["Cross-Origin-Resource-Policy"],
            "same-origin"
        )
        self.assertEqual(
            response["X-Robots-Tag"], "noindex"
        )
        self.assertEqual(
            response["Cache-Control"], "no-store"
        )

    def test_customer_csp_enforced(self):
        pages = [
            "home",
            "accounts:login",
            "accounts:register",
        ]
        for page in pages:
            with self.subTest(page=page):
                response = self.client.get(reverse(page))
                self.assertEqual(response.status_code, 200)
                self.assertIn(
                    "Content-Security-Policy",
                    response,
                )
                self.assertNotIn(
                    "Content-Security-Policy-Report-Only",
                    response,
                )
                policy = response["Content-Security-Policy"]
                self.assertIn("script-src 'self'", policy)
                self.assertIn("style-src 'self'", policy)
                self.assertNotIn("'unsafe-inline'", policy)
                self.assertNotIn("'unsafe-eval'", policy)

    def test_whitenoise_static_headers(self):
        headers = Headers([])
        add_static_security_headers(
            headers,
            "site.css",
            "/static/css/site.css"
        )
        self.assertEqual(
            headers["X-Content-Type-Options"],
            "nosniff"
        )
        self.assertEqual(
            headers["X-Robots-Tag"],
            "noindex"
        )
        self.assertEqual(
            headers["Cross-Origin-Resource-Policy"],
            "same-origin"
        )
        self.assertIsNone(
            headers.get("Cache-Control")
        )

    def test_robots_txt_content(self):
        response = self.client.get("/robots.txt")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            response["Content-Type"].startswith("text/plain")
        )
        self.assertEqual(
            response.content.decode(),
            "User-agent: *\nDisallow: /\n"
        )

    def test_robots_txt_security_headers(self):
        response = self.client.get("/robots.txt")
        self.assertEqual(response["X-Robots-Tag"], "noindex")
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_robots_txt_safe_methods(self):
        response = self.client.head("/robots.txt")
        self.assertEqual(response.status_code, 200)
        response = self.client.post("/robots.txt")
        self.assertEqual(response.status_code, 405)

    @override_settings(SECURE_HSTS_SECONDS=31536000)
    def test_hsts_on_https(self):
        response = self.client.get("/", secure=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Strict-Transport-Security"],
            "max-age=31536000",
        )

    @override_settings(SECURE_HSTS_SECONDS=31536000)
    def test_no_hsts_on_http(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(
            "Strict-Transport-Security",
            response,
        )

    def test_admin_csp_enforced(self):
        response = self.client.get(
            reverse("admin:login")
        )

        self.assertEqual(response.status_code, 200)

        self.assertIn(
            "Content-Security-Policy",
            response,
        )

        self.assertNotIn(
            "Content-Security-Policy-Report-Only",
            response,
        )

        policy = response["Content-Security-Policy"]

        self.assertIn("script-src 'self'", policy)
        self.assertIn("style-src 'self'", policy)
        self.assertNotIn("'unsafe-inline'", policy)
        self.assertNotIn("'unsafe-eval'", policy)

    def test_referrer_policy(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Referrer-Policy"],
            "same-origin",
        )

    def test_cross_origin_opener_policy(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Cross-Origin-Opener-Policy"],
            "same-origin",
        )

    def test_permissions_policy(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)

        policy = response["Permissions-Policy"]

        restricted_features = [
            "camera",
            "microphone",
            "geolocation",
            "payment",
            "usb",
        ]

        for feature in restricted_features:
            with self.subTest(feature=feature):
                self.assertIn(
                    f"{feature}=()",
                    policy,
                )

    def test_non_html_csp_enforced(self):
        paths = [
            "/healthz",
            "/robots.txt",
        ]

        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(path)

                self.assertEqual(response.status_code, 200)

                self.assertIn(
                    "Content-Security-Policy",
                    response,
                )

                policy = response["Content-Security-Policy"]

                self.assertIn("default-src 'none'", policy)
                self.assertIn("frame-ancestors 'none'", policy)

                self.assertNotIn(
                    "Content-Security-Policy-Report-Only",
                    response,
                )

    def test_static_csp_enforced(self):
        headers = Headers([])

        add_static_security_headers(
            headers,
            "site.css",
            "/static/css/site.css",
        )

        policy = headers.get("Content-Security-Policy")

        self.assertIsNotNone(policy)
        self.assertIn("default-src 'none'", policy)
        self.assertIn("frame-ancestors 'none'", policy)

        self.assertIsNone(
            headers.get("Content-Security-Policy-Report-Only")
        )