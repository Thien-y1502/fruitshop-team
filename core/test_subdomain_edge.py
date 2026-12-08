from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpResponse
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from config.settings.admin_security import admin_hosts_from_env, edge_proxy_secret_from_env
from core.middleware import EdgeProxyMiddleware
from core.request_ip import client_ip


def _test_edge_token():
    return "edge-test-" * 4


class TestAdminSecurityHelpers(TestCase):
    def test_admin_hosts_from_env_parses_and_normalizes(self):
        hosts = admin_hosts_from_env({"DJANGO_ADMIN_HOSTS": " Ops-Gate.example.com , admin2.example.com "})
        self.assertEqual(hosts, ("ops-gate.example.com", "admin2.example.com"))

    def test_admin_hosts_from_env_empty(self):
        self.assertEqual(admin_hosts_from_env({}), ())
        self.assertEqual(admin_hosts_from_env({"DJANGO_ADMIN_HOSTS": " , "}), ())

    def test_admin_hosts_from_env_rejects_invalid_hosts(self):
        for bad in ("*.example.com", ".example.com", "bad-.example.com", "a..b.com", "a.com/path", "a.com:443"):
            with self.subTest(bad=bad):
                with self.assertRaises(ImproperlyConfigured):
                    admin_hosts_from_env({"DJANGO_ADMIN_HOSTS": bad})

    def test_edge_proxy_config_from_env(self):
        self.assertEqual(edge_proxy_secret_from_env({}), "")
        self.assertEqual(edge_proxy_secret_from_env({"DJANGO_EDGE_PROXY_SECRET": "   "}), "")
        with self.assertRaises(ImproperlyConfigured):
            edge_proxy_secret_from_env({"DJANGO_EDGE_PROXY_SECRET": "short-value"})
        token = _test_edge_token()
        self.assertEqual(edge_proxy_secret_from_env({"DJANGO_EDGE_PROXY_SECRET": f" {token} "}), token)


@override_settings(
    ALLOWED_HOSTS=["shop.example.com", "ops.example.com", "testserver"],
    ADMIN_HOSTS=("ops.example.com",),
    EDGE_PROXY_SECRET="",
)
class TestSubdomainIsolationMiddleware(TestCase):
    def test_storefront_host_serves_shop_and_blocks_admin(self):
        home_resp = self.client.get("/", HTTP_HOST="shop.example.com")
        self.assertEqual(home_resp.status_code, 200)

        catalog_resp = self.client.get("/san-pham/", HTTP_HOST="shop.example.com")
        self.assertEqual(catalog_resp.status_code, 200)

        admin_prefix = f"/{settings.ADMIN_URL}"
        blocked_paths = [
            "/admin",
            "/admin/",
            "/admin/login/",
            admin_prefix.rstrip("/"),
            admin_prefix,
            f"{admin_prefix}login/",
        ]
        for path in blocked_paths:
            with self.subTest(path=path):
                resp = self.client.get(path, HTTP_HOST="shop.example.com")
                self.assertEqual(resp.status_code, 404)
                self.assertIn("Content-Security-Policy", resp)
                self.assertEqual(resp["X-Frame-Options"], "DENY")
                self.assertEqual(resp["Cache-Control"], "no-store")
                self.assertNotIn("Location", resp)

    def test_admin_host_serves_only_admin_and_allowed_utility_routes(self):
        admin_login_url = reverse("admin:login")
        login_resp = self.client.get(admin_login_url, HTTP_HOST="ops.example.com")
        self.assertEqual(login_resp.status_code, 200)

        robots_resp = self.client.get("/robots.txt", HTTP_HOST="ops.example.com")
        self.assertEqual(robots_resp.status_code, 200)

        health_resp = self.client.get("/healthz", HTTP_HOST="ops.example.com")
        self.assertEqual(health_resp.status_code, 200)

        bare_admin = f"/{settings.ADMIN_URL.rstrip('/')}"
        bare_resp = self.client.get(bare_admin, HTTP_HOST="ops.example.com")
        self.assertIn(bare_resp.status_code, (200, 301, 302))

        blocked_paths = [
            "/",
            "/san-pham/",
            "/accounts/login/",
            "/cart/",
            "/checkout/",
            "/orders/",
            "/admin/",
            "/nonexistent/",
        ]
        for path in blocked_paths:
            with self.subTest(path=path):
                resp = self.client.get(path, HTTP_HOST="ops.example.com")
                self.assertEqual(resp.status_code, 404)
                self.assertIn("Content-Security-Policy", resp)
                self.assertEqual(resp["X-Frame-Options"], "DENY")
                self.assertEqual(resp["Cache-Control"], "no-store")
                self.assertNotIn("Location", resp)
                self.assertNotIn(settings.ADMIN_URL, resp.content.decode("utf-8"))


@override_settings(
    ALLOWED_HOSTS=["shop.example.com", "ops.example.com", "azure.example.internal"],
    ADMIN_HOSTS=("ops.example.com",),
    EDGE_PROXY_SECRET=_test_edge_token(),
    TRUSTED_PROXY_CIDRS=["127.0.0.1/32"],
)
class TestEdgeProxyMiddleware(TestCase):
    def _assert_edge_404(self, response):
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response["X-Frame-Options"], "DENY")
        self.assertEqual(response["Referrer-Policy"], "same-origin")
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(response["Content-Security-Policy"], "default-src 'none'; frame-ancestors 'none'")
        self.assertEqual(response["X-Robots-Tag"], "noindex")

    def test_direct_azure_requests_blocked_except_safe_healthz(self):
        self._assert_edge_404(self.client.get("/", HTTP_HOST="azure.example.internal", REMOTE_ADDR="127.0.0.1"))
        self._assert_edge_404(self.client.post("/healthz", HTTP_HOST="azure.example.internal", REMOTE_ADDR="127.0.0.1"))

        health_get = self.client.get("/healthz", HTTP_HOST="azure.example.internal", REMOTE_ADDR="127.0.0.1")
        self.assertEqual(health_get.status_code, 200)
        self.assertEqual(health_get.json(), {"status": "ok"})

        health_head = self.client.head("/healthz", HTTP_HOST="azure.example.internal", REMOTE_ADDR="127.0.0.1")
        self.assertEqual(health_head.status_code, 200)

    def test_invalid_secret_or_untrusted_peer_rejected(self):
        token = _test_edge_token()
        self._assert_edge_404(
            self.client.get(
                "/",
                HTTP_HOST="azure.example.internal",
                REMOTE_ADDR="127.0.0.1",
                HTTP_X_EDGE_PROXY_SECRET="wrong-" * 6,
                HTTP_X_EDGE_HOST="shop.example.com",
            )
        )
        self._assert_edge_404(
            self.client.get(
                "/",
                HTTP_HOST="azure.example.internal",
                REMOTE_ADDR="10.0.0.5",
                HTTP_X_EDGE_PROXY_SECRET=token,
                HTTP_X_EDGE_HOST="shop.example.com",
            )
        )

    def test_non_ascii_header_does_not_raise_type_error(self):
        factory = RequestFactory()
        request = factory.get(
            "/",
            HTTP_HOST="azure.example.internal",
            REMOTE_ADDR="127.0.0.1",
            HTTP_X_EDGE_PROXY_SECRET="é" * 40,
            HTTP_X_EDGE_HOST="shop.example.com",
        )
        middleware = EdgeProxyMiddleware(lambda req: HttpResponse("ok"))
        self._assert_edge_404(middleware(request))

    @override_settings(TRUSTED_PROXY_CIDRS=[])
    def test_empty_trusted_proxy_cidrs_fails_closed(self):
        resp = self.client.get(
            "/",
            HTTP_HOST="azure.example.internal",
            REMOTE_ADDR="127.0.0.1",
            HTTP_X_EDGE_PROXY_SECRET=_test_edge_token(),
            HTTP_X_EDGE_HOST="shop.example.com",
        )
        self._assert_edge_404(resp)

    def test_missing_or_malformed_edge_host_rejected(self):
        token = _test_edge_token()
        for bad_host in ("", "*.example.com", "bad..host", "shop.example.com:443"):
            with self.subTest(bad_host=bad_host):
                resp = self.client.get(
                    "/",
                    HTTP_HOST="azure.example.internal",
                    REMOTE_ADDR="127.0.0.1",
                    HTTP_X_EDGE_PROXY_SECRET=token,
                    HTTP_X_EDGE_HOST=bad_host,
                )
                self._assert_edge_404(resp)

    def test_valid_edge_proxy_headers_route_by_edge_host(self):
        token = _test_edge_token()
        shop_resp = self.client.get(
            "/",
            HTTP_HOST="azure.example.internal",
            REMOTE_ADDR="127.0.0.1",
            HTTP_X_EDGE_PROXY_SECRET=token,
            HTTP_X_EDGE_HOST="shop.example.com",
            HTTP_X_EDGE_CLIENT_IP="203.0.113.10",
        )
        self.assertEqual(shop_resp.status_code, 200)

        shop_admin_resp = self.client.get(
            reverse("admin:login"),
            HTTP_HOST="azure.example.internal",
            REMOTE_ADDR="127.0.0.1",
            HTTP_X_EDGE_PROXY_SECRET=token,
            HTTP_X_EDGE_HOST="shop.example.com",
            HTTP_X_EDGE_CLIENT_IP="203.0.113.10",
        )
        self.assertEqual(shop_admin_resp.status_code, 404)

        ops_admin_resp = self.client.get(
            reverse("admin:login"),
            HTTP_HOST="azure.example.internal",
            REMOTE_ADDR="127.0.0.1",
            HTTP_X_EDGE_PROXY_SECRET=token,
            HTTP_X_EDGE_HOST="ops.example.com",
            HTTP_X_EDGE_CLIENT_IP="203.0.113.10",
        )
        self.assertEqual(ops_admin_resp.status_code, 200)

        ops_home_resp = self.client.get(
            "/",
            HTTP_HOST="azure.example.internal",
            REMOTE_ADDR="127.0.0.1",
            HTTP_X_EDGE_PROXY_SECRET=token,
            HTTP_X_EDGE_HOST="ops.example.com",
            HTTP_X_EDGE_CLIENT_IP="203.0.113.10",
        )
        self.assertEqual(ops_home_resp.status_code, 404)


@override_settings(TRUSTED_PROXY_CIDRS=["100.100.0.0/17"])
class TestEdgeClientIp(TestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def test_verified_edge_proxy_uses_only_x_edge_client_ip(self):
        request = self.factory.get(
            "/",
            REMOTE_ADDR="100.100.0.5",
            HTTP_X_EDGE_CLIENT_IP="203.0.113.42",
            HTTP_X_FORWARDED_FOR="198.51.100.99",
        )
        request._verified_edge_proxy = True
        self.assertEqual(client_ip(request), "203.0.113.42")

        ipv6_request = self.factory.get(
            "/",
            REMOTE_ADDR="100.100.0.5",
            HTTP_X_EDGE_CLIENT_IP="2001:0db8:0000:0000:0000:0000:0000:0001",
        )
        ipv6_request._verified_edge_proxy = True
        self.assertEqual(client_ip(ipv6_request), "2001:db8::1")

    def test_verified_edge_proxy_fails_closed_on_missing_or_bad_ip(self):
        for bad_ip in ("", "not-an-ip", "203.0.113.1, 203.0.113.2"):
            with self.subTest(bad_ip=bad_ip):
                request = self.factory.get(
                    "/",
                    REMOTE_ADDR="100.100.0.5",
                    HTTP_X_EDGE_CLIENT_IP=bad_ip,
                    HTTP_X_FORWARDED_FOR="198.51.100.99",
                )
                request._verified_edge_proxy = True
                self.assertIsNone(client_ip(request))

    def test_unverified_request_ignores_spoofed_x_edge_client_ip(self):
        request = self.factory.get(
            "/",
            REMOTE_ADDR="100.100.0.5",
            HTTP_X_EDGE_CLIENT_IP="1.2.3.4",
            HTTP_X_FORWARDED_FOR="198.51.100.77",
        )
        self.assertEqual(client_ip(request), "198.51.100.77")

        direct = self.factory.get(
            "/",
            REMOTE_ADDR="192.0.2.15",
            HTTP_X_EDGE_CLIENT_IP="1.2.3.4",
            HTTP_X_FORWARDED_FOR="198.51.100.77",
        )
        self.assertEqual(client_ip(direct), "192.0.2.15")
