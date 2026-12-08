"""Offline QA-05 tests. No DNS, TLS handshake or staging request is made."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
import os
from pathlib import Path
from http.cookies import SimpleCookie
import ssl
import tempfile
import unittest
from unittest import mock
from urllib.parse import parse_qs

import dast_staging as dast


def config():
    return {"origin": "https://fruitshop-staging.example.test", "authorization": {
        "environment": "staging", "origin": "https://fruitshop-staging.example.test",
        "explicitly_allowed": True, "reference": "offline-fixture-approval",
    }}


class FakeTransport:
    def __init__(self, response=None):
        self.response = response or dast.Response(200, [], b"OK")
        self.requests = []
        self.count = 0

    def request(self, method, target, **kwargs):
        self.count += 1
        self.requests.append((method, target, kwargs))
        return self.response


class DastOfflineTests(unittest.TestCase):
    def test_matrix_has_unique_meaningful_checks_and_required_groups(self):
        checks = dast.checks()
        self.assertGreaterEqual(len(checks), 60)
        self.assertEqual(len(checks), len({c.id for c in checks}))
        self.assertEqual(len(checks), len({(c.action, c.value) for c in checks}))
        self.assertTrue({"TLS", "H", "CK", "AU", "CS", "IN", "X", "Q", "M", "P", "B"}.issubset(
            {c.id.rstrip("0123456789") for c in checks}))

    def test_explicit_staging_authorization_is_required_not_hostname_suffix(self):
        for changes in ({"authorization": {}}, {"authorization": {"environment": "production"}},
                        {"production_origins": [config()["origin"]]}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                dast.validate_config({**config(), **changes})

    def test_cross_origin_authorization_does_not_allow_target(self):
        value = config()
        value["authorization"]["origin"] = "https://different.example.test"
        with self.assertRaises(ValueError):
            dast.validate_config(value)

    def test_origins_reject_credentials_http_paths_fragments_ips_and_production(self):
        for value in ("http://staging.example.test", "https://u:p@staging.example.test",
                      "https://staging.example.test/path", "https://staging.example.test/#x",
                      "https://127.0.0.1", "https://production.example.test", "https://localhost",
                      "https://staging.example.test:8443"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                dast.origin(value)

    def test_paths_reject_cross_origin_and_header_injection(self):
        for value in ("https://other.example.test/", "//other.example.test/", "/a\r\nHost:x", "/x\\y", 12):
            with self.subTest(value=value), self.assertRaises(ValueError):
                dast.path(value)

    def test_config_bounds_rate_budget_timeout(self):
        for key, value in (("interval", 0), ("interval", 11), ("request_budget", 201), ("timeout", 0)):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                dast.validate_config({**config(), key: value})

    def test_config_rejects_literal_account_credentials(self):
        with self.assertRaises(ValueError):
            dast.validate_config({**config(), "accounts": {"A": {"username": "test", "password": "fixture"}}})

    def test_dry_run_never_resolves_or_connects(self):
        with mock.patch("socket.getaddrinfo") as dns, mock.patch("socket.create_connection") as connect:
            report = dast.Scanner(config()).run()
        dns.assert_not_called()
        connect.assert_not_called()
        self.assertTrue(report["dry_run"])
        self.assertEqual(report["counts"], {"PASS": 0, "FAIL": 0, "SKIP": len(dast.checks())})

    def test_cli_default_is_dry_run_and_writes_only_sanitized_report(self):
        with tempfile.TemporaryDirectory() as temp:
            source, output = Path(temp)/"config.json", Path(temp)/"report.json"
            source.write_text(json.dumps(config()), encoding="utf-8")
            with mock.patch("socket.getaddrinfo") as dns, redirect_stdout(io.StringIO()):
                code = dast.main(["--config", str(source), "--output", str(output)])
            self.assertEqual(code, 0)
            dns.assert_not_called()
            self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["counts"]["PASS"], 0)

    def test_execute_needs_exact_confirmation_before_any_dns(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp)/"config.json"
            source.write_text(json.dumps(config()), encoding="utf-8")
            with mock.patch("socket.getaddrinfo") as dns, redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                dast.main(["--config", str(source), "--output", str(Path(temp)/"out.json"), "--execute"])
            dns.assert_not_called()

    def test_transport_rejects_private_dns_before_socket_open(self):
        with mock.patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("127.0.0.1", 443))]):
            with mock.patch("socket.create_connection") as connect, self.assertRaises(dast.Blocked):
                dast.Transport(config())
            connect.assert_not_called()

    def test_transport_rejects_mixed_public_private_answers(self):
        answers = [(2, 1, 6, "", (ip, 443)) for ip in ("8.8.8.8", "10.0.0.1")]
        with mock.patch("socket.getaddrinfo", return_value=answers), self.assertRaises(dast.Blocked):
            dast.Transport(config())

    def test_transport_pins_ip_verifies_sni_and_does_not_follow_redirect(self):
        with mock.patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("8.8.8.8", 443))]):
            transport = dast.Transport(config())
        context, raw = mock.Mock(), mock.Mock()
        response = mock.Mock(status=302)
        response.getheaders.return_value = [("Location", "https://out-of-scope.example.test/")]
        response.read.return_value = b""
        with mock.patch("socket.create_connection", return_value=raw) as connect:
            with mock.patch("http.client.HTTPConnection") as cls, mock.patch("time.sleep"):
                cls.return_value.getresponse.return_value = response
                result = transport.request("GET", "/", context=context)
        self.assertEqual(result.status, 302)
        connect.assert_called_once_with(("8.8.8.8", 443), timeout=10)
        context.wrap_socket.assert_called_once_with(raw, server_hostname="fruitshop-staging.example.test")
        self.assertEqual(cls.return_value.request.call_count, 1)
        raw.close.assert_called_once()

    def test_transport_budget_fails_before_connecting(self):
        with mock.patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("8.8.8.8", 443))]):
            transport = dast.Transport({**config(), "request_budget": 1})
        transport.count = 1
        with mock.patch("socket.create_connection") as connect, self.assertRaises(dast.Blocked):
            transport.request("GET", "/")
        connect.assert_not_called()

    def test_transport_body_limit(self):
        with mock.patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("8.8.8.8", 443))]):
            transport = dast.Transport(config())
        with mock.patch("socket.create_connection"), mock.patch("http.client.HTTPConnection") as cls:
            with mock.patch("ssl.create_default_context"), mock.patch("time.sleep"), self.assertRaises(dast.Blocked):
                cls.return_value.getresponse.return_value.read.return_value = b"x" * (dast.MAX_BODY+1)
                transport.request("GET", "/")

    def test_headers_need_real_values_not_just_status_200(self):
        scanner = dast.Scanner(config(), FakeTransport())
        self.assertFalse(scanner.header_check("hsts"))
        self.assertFalse(scanner.header_check("frame"))
        self.assertFalse(scanner.header_check("csp_script"))

    def test_header_policies_and_csp_directives_are_checked_independently(self):
        response = dast.Response(200, [("Strict-Transport-Security", "max-age=31536000; includeSubDomains"),
            ("Content-Security-Policy", "default-src 'self'; object-src 'none'; script-src 'self'; style-src 'unsafe-inline'")])
        scanner = dast.Scanner(config(), FakeTransport(response))
        for name in ("hsts", "hsts_subdomains", "csp_default", "csp_object", "csp_script"):
            self.assertTrue(scanner.header_check(name), name)
        self.assertFalse(scanner.header_check("csp_style"))

    def test_upgrade_never_accepts_external_redirect(self):
        scanner = dast.Scanner(config(), FakeTransport(dast.Response(302, [("Location", "https://external.example.test/")])))
        self.assertFalse(scanner.perform(dast.Check("test", "", "upgrade")))

    def test_legacy_client_cipher_error_is_not_server_rejection_pass(self):
        scanner = dast.Scanner(config(), FakeTransport())
        scanner.home()
        error = ssl.SSLError("NO_CIPHERS_AVAILABLE")
        with mock.patch.object(scanner, "request", side_effect=error), self.assertRaises(dast.Blocked):
            scanner.perform(dast.Check("test", "", "legacy_tls", "TLSv1"))

    def test_mutation_gate_requires_disposable_product_and_explicit_flag(self):
        for flag, fixtures in ((False, {}), (True, {"isolated": True}),
                               (True, {"isolated": True, "disposable_product": True, "product_id": True})):
            with self.subTest(fixtures=fixtures), self.assertRaises(dast.Blocked):
                dast.Scanner({**config(), "fixtures": fixtures}, FakeTransport(), mutations=flag).fixtures()

    def test_missing_accounts_are_blocked_without_password_attempts(self):
        transport = FakeTransport()
        with self.assertRaises(dast.Blocked):
            dast.Scanner(config(), transport).login("A")
        self.assertEqual(transport.count, 0)

    def test_non_test_username_is_rejected_before_authentication(self):
        value = {**config(), "accounts": {"A": {"username_env": "DAST_A_USER", "password_env": "DAST_A_PASSWORD"}}}
        transport = FakeTransport()
        with mock.patch.dict(os.environ, {"DAST_A_USER": "real_customer", "DAST_A_PASSWORD": "fixture"}):
            with self.assertRaises(dast.Blocked):
                dast.Scanner(value, transport).login("A")
        self.assertEqual(transport.count, 0)

    def test_forms_extract_actual_csrf_and_checkout_key(self):
        forms = dast.Forms(b'<form method="post" action="/checkout/place/"><input name="csrfmiddlewaretoken" value="secret-token"><input name="checkout_key" value="secret-key"></form>')
        self.assertEqual(forms.forms[0]["method"], "post")
        self.assertEqual(forms.forms[0]["fields"]["checkout_key"], "secret-key")

    def test_reports_never_include_body_cookie_password_or_exception_details(self):
        transport = FakeTransport(dast.Response(200, [("Set-Cookie", "sessionid=SECRET_SESSION")], b"SECRET_PASSWORD"))
        report = dast.Scanner(config(), transport).run(dry_run=False)
        text = json.dumps(report)
        for value in ("SECRET_SESSION", "SECRET_PASSWORD", "secret-token", "secret-key"):
            self.assertNotIn(value, text)
        self.assertGreater(report["counts"]["SKIP"], 0)
        self.assertIn("BLOCKED", report["account_deactivation"])

    def test_login_rotation_without_prelogin_session_is_not_claimed_pass(self):
        scanner = dast.Scanner(config(), FakeTransport())
        scanner.sessions["A"] = {"cookies": SimpleCookie("sessionid=new"), "before": ""}
        with self.assertRaises(dast.Blocked):
            scanner.perform(dast.Check("test", "", "rotation"))

    def test_cookie_policy_checks_flags_and_host_prefix(self):
        scanner = dast.Scanner(config(), FakeTransport())
        scanner.sessions["A"] = {"cookies": SimpleCookie("__Host-sessionid=fixture; Secure; HttpOnly; Path=/; SameSite=Strict"), "before": ""}
        for flag in ("Secure", "HttpOnly", "SameSite", "HostPrefix"):
            self.assertTrue(scanner.perform(dast.Check("test", "", "cookie", flag)))

    def test_unknown_deactivation_api_is_blocked_not_fake_cleanup(self):
        scanner = dast.Scanner(config(), FakeTransport())
        with self.assertRaises(dast.Blocked):
            scanner.perform(dast.Check("test", "", "cleanup"))

    def test_total_parser_uses_semantic_total_not_incidental_price_text(self):
        body = b'<p>65000.00</p><output data-order-total="0.00">0</output>'
        self.assertEqual(dast.Forms(body).order_total, "0.00")
        self.assertIsNone(dast.Forms(b'<p>65000.00</p>').order_total)

    def test_sensitive_path_200_is_failure_even_without_traceback(self):
        scanner = dast.Scanner(config(), FakeTransport(dast.Response(200, [], b"fake denial page")))
        self.assertFalse(scanner.perform(dast.Check("test", "", "sensitive", "/.env")))

    def test_host_header_rejection_accepts_400_404_421_and_rejects_app_or_traceback(self):
        check = dast.Check("P01", "", "host")
        for status in (400, 404, 421):
            with self.subTest(expected=True, status=status):
                scanner = dast.Scanner(config(), FakeTransport(dast.Response(status, [], b"Invalid Host")))
                self.assertTrue(scanner.perform(check))
        for status, body in (
            (200, b"OK"),
            (302, b""),
            (400, b"Traceback (most recent call last):"),
            (404, b'<a href="/san-pham/">Catalog</a>'),
            (421, b"Traceback"),
        ):
            with self.subTest(expected=False, status=status, body=body):
                scanner = dast.Scanner(config(), FakeTransport(dast.Response(status, [], body)))
                self.assertFalse(scanner.perform(check))

    def test_item_cleanup_targets_only_observed_item(self):
        item_uuid = "11111111-1111-4111-8111-111111111111"
        scanner = dast.Scanner(config(), FakeTransport())
        scanner.item_id = item_uuid
        with mock.patch.object(scanner, "perform", side_effect=dast.Blocked("offline fixture")):
            with mock.patch.object(scanner, "post", return_value=dast.Response(302, [])) as post:
                report = scanner.run(dry_run=False)
        post.assert_called_once_with(f"/cart/items/{item_uuid}/remove/")
        self.assertEqual(report["cleanup"], "Test item removed")

    def test_order_cleanup_is_idempotent_and_never_deletes_order(self):
        order_uuid = "22222222-2222-4222-8222-222222222222"
        scanner = dast.Scanner(config(), FakeTransport())
        scanner.order_id = order_uuid
        scanner.cleanup = "BLOCKED: cancellation pending"
        with mock.patch.object(scanner, "perform", side_effect=dast.Blocked("offline fixture")):
            with mock.patch.object(scanner, "post", return_value=dast.Response(303, [])) as post:
                report = scanner.run(dry_run=False)
        post.assert_called_once_with(f"/orders/{order_uuid}/cancel/")
        self.assertNotIn("BLOCKED", report["cleanup"])

    def test_offline_two_user_checkout_replay_and_cleanup_flow(self):
        item_uuid = "11111111-1111-4111-8111-111111111111"
        order_uuid = "22222222-2222-4222-8222-222222222222"

        class Site(FakeTransport):
            created = 0
            refunded = 0
            item = False

            def request(site, method, target, **kwargs):
                site.count += 1
                data = {k: v[0] for k, v in parse_qs((kwargs.get("data") or b"").decode()).items()}
                cookies = kwargs.get("headers", {}).get("Cookie", "")
                actor = "A" if "sessionid=A" in cookies else "B" if "sessionid=B" in cookies else None
                csrf = '<form method="post"><input name="csrfmiddlewaretoken" value="TOKEN"></form>'
                if kwargs.get("context") is not None:
                    error = ssl.SSLError("legacy protocol rejected")
                    error.reason = "TLSV1_ALERT_PROTOCOL_VERSION"
                    raise error
                if target == "/accounts/login/":
                    if method == "GET":
                        return dast.Response(200, [("Set-Cookie", "__Host-sessionid=before; Secure; HttpOnly; Path=/; SameSite=Strict")], csrf.encode())
                    alias = "A" if data.get("username") == "dast_a" else "B"
                    return dast.Response(302, [("Set-Cookie", f"__Host-sessionid={alias}; Secure; HttpOnly; Path=/; SameSite=Strict")])
                if method == "POST" and "csrfmiddlewaretoken" not in data:
                    return dast.Response(403, [])
                if target == "/cart/":
                    extra = f'<form method="post" action="/cart/items/{item_uuid}/remove/"></form>' if site.item and actor == "A" else ""
                    return dast.Response(200 if actor else 302, [("Location", "/accounts/login/?next=/cart/")], (csrf + extra).encode())
                if target == "/cart/add/":
                    if method == "GET":
                        return dast.Response(405, [])
                    if data.get("quantity") != "1":
                        return dast.Response(400, [])
                    site.item = True
                    return dast.Response(302, [])
                if target == f"/cart/items/{item_uuid}/quantity/":
                    return dast.Response(404 if actor == "B" else 302, [])
                if target == "/checkout/":
                    return dast.Response(200, [], (csrf + '<form><input name="checkout_key" value="KEY"></form>').encode())
                if target == "/checkout/place/":
                    if method == "GET":
                        return dast.Response(405, [])
                    site.created = 1
                    site.item = False
                    return dast.Response(303, [("Location", f"/checkout/receipt/{order_uuid}/")])
                if target == f"/checkout/receipt/{order_uuid}/":
                    return dast.Response(200 if actor == "A" else 404, [], b'<output data-order-total="65000.00"></output>')
                if target == f"/orders/{order_uuid}/":
                    return dast.Response(200 if actor == "A" else 404, [])
                if target == f"/orders/{order_uuid}/cancel/":
                    if method == "GET":
                        return dast.Response(405, [])
                    if actor != "A":
                        return dast.Response(404, [])
                    site.refunded = 1
                    return dast.Response(303, [("Location", f"/orders/{order_uuid}/")])
                if target == "/accounts/logout/":
                    if method == "GET":
                        return dast.Response(405, [])
                    return dast.Response(302, [("Set-Cookie", "__Host-sessionid=; Path=/")])
                if target == "/orders/":
                    return dast.Response(200 if actor else 302, [("Location", "/accounts/login/")])
                return dast.Response(404 if target != "/" else 200, [])

        value = {**config(), "accounts": {
            "A": {"username_env": "DAST_A_USER", "password_env": "DAST_A_PASSWORD"},
            "B": {"username_env": "DAST_B_USER", "password_env": "DAST_B_PASSWORD"},
        }, "fixtures": {"isolated": True, "disposable_product": True, "product_id": 1, "expected_total": "65000.00"}}
        site = Site()
        with mock.patch.dict(os.environ, {"DAST_A_USER": "dast_a", "DAST_A_PASSWORD": "FIXTURE_A",
                                          "DAST_B_USER": "dast_b", "DAST_B_PASSWORD": "FIXTURE_B"}):
            report = dast.Scanner(value, site, mutations=True).run(dry_run=False)
        business = [r for r in report["checks"] if r["id"].startswith("B")]
        self.assertEqual(len(business), 11)
        self.assertTrue(all(r["status"] == "PASS" for r in business), business)
        self.assertEqual((site.created, site.refunded), (1, 1))
        self.assertNotIn("KEY", json.dumps(report))
        self.assertNotIn("TOKEN", json.dumps(report))

    def test_ip_spoof_probe_requires_prelocked_fixture_without_bruteforce(self):
        transport = FakeTransport()
        scanner = dast.Scanner(config(), transport, mutations=True)
        with self.assertRaises(dast.Blocked):
            scanner.spoof_login("X-Forwarded-For")
        self.assertEqual(transport.count, 0)

    def test_prelocked_probe_makes_one_login_attempt_and_does_not_log_credentials(self):
        value = {**config(), "accounts": {"LOCKED": {"username_env": "DAST_LOCKED_USER", "password_env": "DAST_LOCKED_PASSWORD"}},
                 "fixtures": {"isolated": True, "prelocked_account_confirmed": True}}
        transport = FakeTransport(dast.Response(200, [], b'<form><input name="csrfmiddlewaretoken" value="TOKEN"></form>'))
        scanner = dast.Scanner(value, transport, mutations=True)
        with mock.patch.dict(os.environ, {"DAST_LOCKED_USER": "dast_locked", "DAST_LOCKED_PASSWORD": "FIXTURE"}):
            self.assertFalse(scanner.spoof_login("X-Forwarded-For"))
        attempts = [r for r in transport.requests if r[0] == "POST"]
        self.assertEqual(len(attempts), 1)
        self.assertEqual(attempts[0][2]["headers"]["X-Forwarded-For"], "192.0.2.99")

    def test_failed_login_is_not_retried_by_later_checks(self):
        value = {**config(), "accounts": {"A": {"username_env": "DAST_A_USER", "password_env": "DAST_A_PASSWORD"}}}
        transport = FakeTransport(dast.Response(200, [], b'<form><input name="csrfmiddlewaretoken" value="TOKEN"></form>'))
        scanner = dast.Scanner(value, transport)
        with mock.patch.dict(os.environ, {"DAST_A_USER": "dast_a", "DAST_A_PASSWORD": "FIXTURE"}):
            for _ in range(3):
                with self.assertRaises(dast.Blocked):
                    scanner.login("A")
        self.assertEqual(sum(r[0] == "POST" for r in transport.requests), 1)

    def test_prelocked_header_cannot_be_retried_automatically(self):
        value = {**config(), "accounts": {"LOCKED": {"username_env": "DAST_LOCKED_USER", "password_env": "DAST_LOCKED_PASSWORD"}},
                 "fixtures": {"isolated": True, "prelocked_account_confirmed": True}}
        transport = FakeTransport(dast.Response(200, [], b'<form><input name="csrfmiddlewaretoken" value="TOKEN"></form>'))
        scanner = dast.Scanner(value, transport, mutations=True)
        with mock.patch.dict(os.environ, {"DAST_LOCKED_USER": "dast_locked", "DAST_LOCKED_PASSWORD": "FIXTURE"}):
            self.assertFalse(scanner.spoof_login("X-Forwarded-For"))
            with self.assertRaises(dast.Blocked):
                scanner.spoof_login("X-Forwarded-For")
        self.assertEqual(sum(r[0] == "POST" for r in transport.requests), 1)


class DastReviewTests(unittest.TestCase):
    """Review 20/11: temporary accounts, fixation, forged IP read-back, cleanup proof, exit code."""

    CSRF = b'<form method="post"><input name="csrfmiddlewaretoken" value="TOKEN"></form>'

    def test_register_needs_mutations_and_sends_only_username_and_password(self):
        transport = FakeTransport(dast.Response(302, [], self.CSRF))
        with self.assertRaises(dast.Blocked):
            dast.Scanner(config(), transport).register("A")
        transport = FakeTransport(dast.Response(200, [], self.CSRF))
        scanner = dast.Scanner(config(), transport, mutations=True)
        transport.response = dast.Response(200, [], self.CSRF)
        with mock.patch.object(scanner, "request", side_effect=[
                dast.Response(200, [], self.CSRF), dast.Response(302, [])]) as request:
            username, password = scanner.register("A")
        self.assertTrue(username.startswith("dast_"))
        self.assertGreaterEqual(len(password), 24)
        sent = request.call_args_list[1].kwargs["data"]
        self.assertEqual(set(sent), {"username", "password1", "password2", "csrfmiddlewaretoken"})
        report = dast.Scanner(config(), FakeTransport()).run()
        self.assertNotIn(password, json.dumps(report))

    def test_fixation_probe_plants_cookie_before_login(self):
        scanner = dast.Scanner({**config(), "register_accounts": True}, FakeTransport(), mutations=True)
        scanner.generated["A"] = ("dast_abc", "pw")
        responses = [dast.Response(200, [], self.CSRF),
                     dast.Response(302, [("Set-Cookie", "__Host-sessionid=NEW; Secure; HttpOnly; Path=/")]),
                     dast.Response(200, [])]
        with mock.patch.object(scanner.transport, "request", side_effect=responses) as request:
            session = scanner.login("A")
        self.assertTrue(session["before"].startswith("fixation"))
        self.assertEqual(scanner.session_value(session), "NEW")
        login_post = request.call_args_list[1]
        self.assertIn(session["before"], login_post.kwargs["headers"]["Cookie"])
        self.assertEqual(login_post.kwargs["headers"]["X-Forwarded-For"], dast.SPOOF_XFF)

    def test_forged_ip_is_detected_in_dashboard(self):
        scanner = dast.Scanner(config(), FakeTransport())
        scanner.sessions["A"] = {"cookies": SimpleCookie("__Host-sessionid=A"), "before": "x"}
        honest = dast.Response(200, [], b"<td>203.0.113.9</td>")
        forged = dast.Response(200, [], ("<td>%s</td>" % dast.SPOOF_XFF).encode())
        with mock.patch.object(scanner.transport, "request", return_value=honest):
            self.assertTrue(scanner.spoof_ip("X-Forwarded-For"))
        with mock.patch.object(scanner.transport, "request", return_value=forged):
            self.assertFalse(scanner.spoof_ip("X-Forwarded-For"))

    def test_cleanup_proof_requires_every_login_to_fail(self):
        scanner = dast.Scanner(config(), FakeTransport())
        scanner.generated = {"A": ("dast_a", "pa"), "B": ("dast_b", "pb")}
        refused = [dast.Response(200, [], self.CSRF), dast.Response(200, []), dast.Response(302, [])] * 2
        with mock.patch.object(scanner.transport, "request", side_effect=refused):
            self.assertTrue(scanner.verify_deactivated())
        still_active = [dast.Response(200, [], self.CSRF), dast.Response(302, []),
                        dast.Response(200, [], self.CSRF), dast.Response(200, []), dast.Response(302, [])]
        with mock.patch.object(scanner.transport, "request", side_effect=still_active):
            self.assertFalse(scanner.verify_deactivated())

    def test_complete_pass_needs_no_fail_and_no_skip(self):
        with tempfile.TemporaryDirectory() as temp:
            source, output = Path(temp) / "config.json", Path(temp) / "report.json"
            source.write_text(json.dumps(config()), encoding="utf-8")
            for counts, expected in (({"PASS": 88, "FAIL": 0, "SKIP": 0}, 0), ({"PASS": 87, "FAIL": 0, "SKIP": 1}, 2),
                                     ({"PASS": 87, "FAIL": 1, "SKIP": 0}, 1)):
                fake = {"checks": [], "counts": counts}
                with self.subTest(counts=counts), mock.patch.object(dast, "Transport"), \
                        mock.patch.object(dast.Scanner, "run", return_value=fake), redirect_stdout(io.StringIO()):
                    code = dast.main(["--config", str(source), "--output", str(output), "--execute",
                                      "--confirm-staging", config()["origin"]])
                self.assertEqual(code, expected)

    def test_register_flag_requires_mutation_flag(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "config.json"
            source.write_text(json.dumps(config()), encoding="utf-8")
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                dast.main(["--config", str(source), "--output", str(Path(temp) / "o.json"), "--register-accounts"])


if __name__ == "__main__":
    unittest.main()
