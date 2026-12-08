"""QA-05: scoped staging checks using only the Python standard library.

Default is offline dry-run. Network needs an explicit staging authorization file
and --execute --confirm-staging ORIGIN. Mutations additionally need disposable
fixtures and --allow-mutations.

With --register-accounts (needs --allow-mutations) two temporary customers
"dast_<random>" are registered through the real form. Their passwords exist only
in memory. With --await-cleanup-file the run then waits until the team has run
``manage.py deactivate_test_accounts --prefix dast_`` and created that file, and
proves the accounts can no longer log in (AU09). No password guessing is done:
the IP-spoofing checks use one successful login and read back the IP the server
recorded. Never use a PASS here as evidence of database grants or concurrency.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
import http.client
from http.cookies import SimpleCookie
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import time
from urllib.parse import urlencode, urlsplit
import warnings


MAX_BODY = 262144
MAX_REQUESTS = 200
SPOOF_XFF = "192.0.2.99"
SPOOF_APPENGINE = "198.51.100.77"


class Blocked(Exception):
    """Missing authorization, fixture, protocol support or cleanup capability."""


@dataclass(frozen=True)
class Check:
    id: str
    description: str
    action: str
    value: str = ""


@dataclass
class Result:
    id: str
    description: str
    status: str
    reason: str
    evidence: dict = field(default_factory=dict)


@dataclass
class Response:
    status: int
    headers: list[tuple[str, str]]
    body: bytes = b""

    def header(self, name):
        return next((v for k, v in self.headers if k.lower() == name.lower()), "")


class Forms(HTMLParser):
    def __init__(self, body):
        super().__init__()
        self.forms = []
        self.current = None
        self.order_total = None
        self.feed(body.decode("utf-8", errors="replace"))

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "data-order-total" in attrs:
            self.order_total = attrs["data-order-total"]
        if tag == "form":
            self.current = {"action": attrs.get("action", ""), "method": attrs.get("method", "get").lower(), "fields": {}}
            self.forms.append(self.current)
        elif tag == "input" and self.current is not None and attrs.get("name"):
            self.current["fields"][attrs["name"]] = attrs.get("value", "")

    def handle_endtag(self, tag):
        if tag == "form":
            self.current = None


def origin(value):
    parts = urlsplit(value)
    if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password
            or parts.path not in ("", "/") or parts.query or parts.fragment
            or parts.port not in (None, 443)):
        raise ValueError("An HTTPS origin without credentials, path or custom port is required")
    host = parts.hostname.lower()
    if not re.fullmatch(r"[a-z0-9]+(?:[a-z0-9.-]*[a-z0-9])?", host) or "." not in host:
        raise ValueError("A DNS hostname is required")
    if any(label in {"prod", "production"} for label in host.split(".")):
        raise ValueError("Production hostnames are forbidden")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("An IP address is not a staging authorization")
    return "https://" + host


def path(value):
    if not isinstance(value, str):
        raise ValueError("A relative path string is required")
    parts = urlsplit(value)
    if (not value.startswith("/") or value.startswith("//")
            or parts.scheme or parts.netloc or parts.fragment
            or any(c in value for c in ("\r", "\n", "\\"))):
        raise ValueError("Only same-origin relative request paths are allowed")
    return value


def validate_config(config):
    target = origin(config["origin"])
    authorization = config.get("authorization", {})
    if (authorization.get("environment") != "staging" or authorization.get("origin") != target
            or authorization.get("explicitly_allowed") is not True or not authorization.get("reference")):
        raise ValueError("Explicit staging authorization for this exact origin is required")
    if target in config.get("production_origins", []):
        raise ValueError("Target is declared production")
    for key in ("login_path", "logout_path", "catalog_path", "static_path", "register_path", "dashboard_path"):
        if key in config:
            path(config[key])
    if not 0.5 <= config.get("interval", 1.0) <= 10:
        raise ValueError("Request interval must be 0.5 to 10 seconds")
    if not 1 <= config.get("request_budget", MAX_REQUESTS) <= MAX_REQUESTS:
        raise ValueError(f"Request budget must be 1 to {MAX_REQUESTS}")
    if not 1 <= config.get("timeout", 10) <= 20:
        raise ValueError("Timeout must be 1 to 20 seconds")
    for account in config.get("accounts", {}).values():
        # Credentials are referenced by environment variable name, never literal
        # values in config or reports. Accounts must be provisioned by the team.
        if (not re.fullmatch(r"[A-Z][A-Z0-9_]*", account.get("username_env", ""))
                or not re.fullmatch(r"[A-Z][A-Z0-9_]*", account.get("password_env", ""))):
            raise ValueError("Account credentials must use environment variable references")
        if set(account) - {"username_env", "password_env"}:
            raise ValueError("Unexpected account configuration field")
    return {**config, "origin": target}


class Transport:
    """No proxies/redirects. Resolve once, pin a public IP, verify original SNI.

    This avoids following an out-of-scope redirect or a second DNS resolution
    after the scope check. Connections and response sizes are bounded.
    """
    def __init__(self, config):
        self.host = urlsplit(config["origin"]).hostname
        addresses = socket.getaddrinfo(self.host, 443, type=socket.SOCK_STREAM)
        ips = sorted({a[4][0] for a in addresses})
        if not ips or any(not ipaddress.ip_address(ip).is_global for ip in ips):
            raise Blocked("DNS includes a non-public address; no requests sent")
        self.ip = ips[0]
        self.interval = config.get("interval", 1.0)
        self.timeout = config.get("timeout", 10)
        self.budget = config.get("request_budget", MAX_REQUESTS)
        self.last = 0.0
        self.count = 0

    def request(self, method, request_path, *, headers=None, data=None, plain=False, context=None):
        request_path = path(request_path)
        if method not in {"GET", "HEAD", "POST", "TRACE", "OPTIONS"}:
            raise ValueError("Unsupported probe method")
        if self.count >= self.budget:
            raise Blocked("Request budget exhausted")
        time.sleep(max(0, self.interval - (time.monotonic() - self.last)))
        self.count += 1
        self.last = time.monotonic()
        port = 80 if plain else 443
        raw = socket.create_connection((self.ip, port), timeout=self.timeout)
        conn = http.client.HTTPConnection(self.host, port, timeout=self.timeout)
        try:
            conn.sock = raw if plain else (context or ssl.create_default_context()).wrap_socket(raw, server_hostname=self.host)
            # Explicit socket: HTTPConnection must not resolve/connect again.
            sent_headers = {"Host": self.host, "User-Agent": "FruitShop-TV3-staging-check/1", **(headers or {})}
            conn.request(method, request_path, body=data, headers=sent_headers)
            response = conn.getresponse()
            body = response.read(MAX_BODY + 1)
            if len(body) > MAX_BODY:
                raise Blocked("Response exceeds bounded capture size")
            return Response(response.status, response.getheaders(), body)
        finally:
            conn.close()
            raw.close()


def checks():
    items = [Check("TLS01", "Verified certificate and hostname over HTTPS", "home"),
             Check("TLS02", "Server rejects TLS 1.0", "legacy_tls", "TLSv1"),
             Check("TLS03", "Server rejects TLS 1.1", "legacy_tls", "TLSv1_1"),
             Check("TLS04", "HTTP redirects to the exact approved HTTPS origin", "upgrade")]
    for code, description, value in (
        ("H01", "HSTS lasts at least one year", "hsts"),
        ("H02", "HSTS includes subdomains", "hsts_subdomains"),
        ("H03", "Clickjacking protection is DENY", "frame"),
        ("H04", "MIME sniffing disabled", "nosniff"),
        ("H05", "Referrer policy is same-origin", "referrer"),
        ("H06", "COOP isolates browsing context", "coop"),
        ("H07", "COEP requires cross-origin opt-in", "coep"),
        ("H08", "CORP limits resource sharing", "corp"),
        ("H09", "Permissions-Policy restricts camera", "camera"),
        ("H10", "Permissions-Policy restricts microphone", "microphone"),
        ("H11", "Permissions-Policy restricts geolocation", "geolocation"),
        ("H12", "Dynamic pages are no-store", "cache"),
        ("H13", "Robots indexing disabled in response", "robots"),
        ("H14", "CSP restricts default sources", "csp_default"),
        ("H15", "CSP disallows unsafe script sources", "csp_script"),
        ("H16", "CSP disallows unsafe style sources", "csp_style"),
        ("H17", "CSP blocks object embedding", "csp_object"),
        ("H18", "CSP restricts base URI", "csp_base"),
        ("H19", "CSP restricts form action", "csp_form"),
        ("H20", "Static assets have MIME sniffing protection", "static_nosniff"),
        ("H21", "Static assets have CSP default-src 'none'", "static_csp"),
        ("H22", "Static assets have clickjacking protection", "static_frame"),
        ("H23", "Static assets limit cross-origin use (CORP)", "static_corp"),
        ("H24", "Server header does not reveal a version", "server_version"),
    ):
        items.append(Check(code, description, "header", value))
    for code, name in (("CK01", "Secure"), ("CK02", "HttpOnly"), ("CK03", "SameSite"), ("CK04", "HostPrefix")):
        items.append(Check(code, "Session cookie " + name, "cookie", name))
    for code, page in (("AU01", "cart"), ("AU02", "checkout"), ("AU03", "orders")):
        items.append(Check(code, "Anonymous " + page + " redirects to login", "anonymous", page))
    items += [Check("AU04", "Real customer login A", "login", "A"),
              Check("AU05", "Real customer login B", "login", "B"),
              Check("AU06", "Login rotates session identifier", "rotation"),
              Check("AU07", "Logout refuses GET", "logout_method"),
              Check("AU08", "Logout invalidates authenticated access", "logout"),
              Check("AU09", "Temporary accounts deactivated: login refused afterwards", "cleanup"),
              Check("AU10", "Forged X-Forwarded-For is not recorded as client IP", "spoof_ip", "X-Forwarded-For"),
              Check("AU11", "Forged X-AppEngine-User-IP is not recorded as client IP", "spoof_ip", "X-AppEngine-User-IP")]
    for code, page in (("CS01", "cart/add"), ("CS02", "checkout/place"), ("CS03", "orders/{order}/cancel"),
                       ("CS04", "cart/items/{item}/quantity"), ("CS05", "cart/items/{item}/remove"),
                       ("CS06", "accounts/logout")):
        items.append(Check(code, "Missing CSRF rejected: " + page, "csrf", page))
    for code, value in (("IN01", "0"), ("IN02", "-1"), ("IN03", "101"), ("IN04", "1.5"),
                        ("IN05", "true"), ("IN06", "1e0"), ("IN07", "\u0661"), ("IN12", str(10**30))):
        items.append(Check(code, "Reject quantity " + value, "quantity", value))
    for code, value in (("IN08", "0"), ("IN09", "-1"), ("IN10", str(2**63)), ("IN11", "1 OR 1=1")):
        items.append(Check(code, "Reject invalid receipt ID " + value, "bad_id", value))
    items += [Check("X01", "Search script payload cannot appear as raw markup", "search_xss"),
              Check("Q01", "Search SQL payload treated as text", "search_sql"),
              Check("Q02", "Overlength search has controlled response", "search_long"),
              Check("M01", "Cart add refuses GET", "method", "/cart/add/"),
              Check("M02", "Checkout place refuses GET", "method", "/checkout/place/"),
              Check("M03", "Cancel refuses GET", "cancel_method"),
              Check("M04", "TRACE is disabled", "trace"),
              Check("P01", "Unknown Host header rejected", "host")]
    for code, value in (("P02", "/.env"), ("P03", "/.git/config"), ("P04", "/db.sqlite3"),
                        ("P05", "/config/settings/production.py"), ("P06", "/backup.sql"),
                        ("P07", "/server-status"), ("P08", "/%2e%2e/%2e%2e/etc/passwd"), ("P09", "/admin/")):
        items.append(Check(code, "Sensitive path is not exposed: " + value, "sensitive", value))
    items += [Check("B01", "Add designated disposable Product to empty test cart", "add"),
              Check("B02", "A can read its created Order", "own_order"),
              Check("B03", "B cannot read A Order", "idor_read"),
              Check("B04", "B cannot cancel A Order", "idor_cancel"),
              Check("B05", "Checkout uses server price despite forged price/total", "server_total"),
              Check("B06", "Same checkout key replays same receipt", "replay"),
              Check("B07", "Cancel test Order succeeds", "cancel"),
              Check("B08", "Repeated cancellation is idempotent at HTTP level", "cancel_again"),
              Check("B09", "B cannot update A CartItem", "idor_item"),
              Check("B10", "B cannot remove A CartItem", "idor_item_remove"),
              Check("B11", "B cannot read A checkout receipt", "idor_receipt")]
    return items


class Scanner:
    def __init__(self, config, transport=None, *, mutations=False):
        self.config = validate_config(config)
        self.transport = transport
        self.mutations = mutations
        self.cache = {}
        self.sessions = {}
        self.login_attempted = set()
        self.spoof_attempted = set()
        self.order_id = None
        self.item_id = None
        self.key = None
        self.cleanup = "not_started"
        self.last_observation = {}
        self.generated = {}
        self.deactivation = "BLOCKED: requires team verification"

    def request(self, method, target, *, session=None, data=None, headers=None, plain=False, context=None):
        sent = dict(headers or {})
        if session:
            sent["Cookie"] = "; ".join(k + "=" + v.value for k, v in session["cookies"].items())
        if data is not None:
            data = urlencode(data).encode("ascii")
            sent["Content-Type"] = "application/x-www-form-urlencoded"
        response = self.transport.request(method, target, headers=sent, data=data, plain=plain, context=context)
        self.last_observation = {"method": method, "status_code": response.status, "body_bytes": len(response.body)}
        if session is not None:
            for name, value in response.headers:
                if name.lower() == "set-cookie":
                    session["cookies"].load(value)
        return response

    def home(self):
        if "home" not in self.cache:
            self.cache["home"] = self.request("GET", "/")
        if self.cache["home"].status != 200:
            raise Blocked("Approved target homepage unavailable")
        return self.cache["home"]

    def register(self, alias):
        """Create one temporary customer through the real registration form (FR-02)."""
        if alias in self.generated:
            return self.generated[alias]
        if not self.mutations:
            raise Blocked("Registering temporary accounts needs --allow-mutations")
        username, password = "dast_" + secrets.token_hex(6), secrets.token_urlsafe(24)
        session = {"cookies": SimpleCookie()}
        register_path = self.config.get("register_path", "/accounts/register/")
        page = self.request("GET", register_path, session=session)
        form = next((f for f in Forms(page.body).forms if "csrfmiddlewaretoken" in f["fields"]), None)
        if not form:
            raise Blocked("Real registration form/CSRF token unavailable")
        response = self.request("POST", register_path, session=session,
                                headers={"Referer": self.config["origin"] + register_path},
                                data={"username": username, "password1": password, "password2": password,
                                      "csrfmiddlewaretoken": form["fields"]["csrfmiddlewaretoken"]})
        if response.status != 302:
            raise Blocked("Temporary account registration was refused")
        self.generated[alias] = (username, password)
        return self.generated[alias]

    def credentials(self, alias):
        if self.config.get("register_accounts"):
            return self.register(alias)
        credentials = self.config.get("accounts", {}).get(alias)
        if not credentials:
            raise Blocked("Designated test account is not configured")
        username, password = (os.environ.get(credentials[k], "") for k in ("username_env", "password_env"))
        if not username.startswith("dast_") or not password:
            raise Blocked("Only pre-provisioned dast_ fixture accounts may be used")
        for other_alias, other in self.config.get("accounts", {}).items():
            if other_alias != alias and os.environ.get(other["username_env"]) == username:
                raise Blocked("A/B fixture accounts must be distinct")
        return username, password

    def login(self, alias):
        if alias in self.sessions:
            return self.sessions[alias]
        if alias in self.login_attempted:
            raise Blocked("Login already attempted once for this fixture; no password retries")
        username, password = self.credentials(alias)
        session = {"cookies": SimpleCookie(), "before": ""}
        login_path = self.config.get("login_path", "/accounts/login/")
        page = self.request("GET", login_path, session=session)
        form = next((f for f in Forms(page.body).forms if "csrfmiddlewaretoken" in f["fields"]), None)
        if not form:
            raise Blocked("Real login form/CSRF token unavailable")
        # Session fixation probe: plant an attacker-chosen session ID before logging in (SR-15).
        if not self.session_value(session):
            session["cookies"][self.config.get("session_cookie", "__Host-sessionid")] = (
                "fixation" + secrets.token_hex(16))
        session["before"] = self.session_value(session)
        self.login_attempted.add(alias)
        headers = {"Referer": self.config["origin"] + login_path}
        if alias == "A":
            # One real login carrying forged client-IP headers; AU10/AU11 read back what was recorded.
            headers.update({"X-Forwarded-For": SPOOF_XFF, "X-AppEngine-User-IP": SPOOF_APPENGINE})
        response = self.request("POST", login_path, session=session, headers=headers,
                                data={"username": username, "password": password, "csrfmiddlewaretoken": form["fields"]["csrfmiddlewaretoken"]})
        if response.status != 302:
            raise Blocked("Real test account login failed; no password retries")
        if self.request("GET", "/cart/", session=session).status != 200:
            raise Blocked("Authenticated cart unavailable; login not proven")
        self.sessions[alias] = session
        return session

    def planted_session_rejected(self, session):
        planted = {"cookies": SimpleCookie()}
        planted["cookies"][self.config.get("session_cookie", "__Host-sessionid")] = session["before"]
        return self.request("GET", "/cart/", session=planted).status == 302

    def spoof_ip(self, header):
        """The dashboard lists the IP recorded for the login; it must not be the forged value."""
        session = self.login("A")
        page = self.request("GET", self.config.get("dashboard_path", "/accounts/"), session=session)
        if page.status != 200:
            raise Blocked("Account dashboard unavailable")
        forged = SPOOF_XFF if header == "X-Forwarded-For" else SPOOF_APPENGINE
        recorded = re.findall(rb"<td>\s*([0-9a-fA-F:.]{3,45})\s*</td>", page.body)
        self.last_observation = {"status_code": page.status, "ip_rows": len(recorded)}
        return bool(recorded) and forged.encode() not in page.body

    def verify_deactivated(self):
        """AU09: every generated account must be refused after the team's deactivation job."""
        if not self.generated:
            raise Blocked("No temporary accounts were registered by this run")
        refused = 0
        login_path = self.config.get("login_path", "/accounts/login/")
        for username, password in self.generated.values():
            session = {"cookies": SimpleCookie()}
            page = self.request("GET", login_path, session=session)
            form = next((f for f in Forms(page.body).forms if "csrfmiddlewaretoken" in f["fields"]), None)
            if not form:
                raise Blocked("Real login form/CSRF token unavailable")
            response = self.request("POST", login_path, session=session,
                                    headers={"Referer": self.config["origin"] + login_path},
                                    data={"username": username, "password": password,
                                          "csrfmiddlewaretoken": form["fields"]["csrfmiddlewaretoken"]})
            if response.status != 302 and self.request("GET", "/cart/", session=session).status == 302:
                refused += 1
        self.last_observation = {"accounts": len(self.generated), "refused": refused}
        return refused == len(self.generated)

    def await_cleanup(self, check):
        """Wait for the team's deactivation job (signalled by a file), then prove the logins fail."""
        marker = Path(self.config["await_cleanup_file"])
        deadline = time.monotonic() + self.config.get("await_seconds", 900)
        print(f"CLEANUP: run 'manage.py deactivate_test_accounts --prefix dast_' then create {marker}", flush=True)
        while not marker.exists():
            if time.monotonic() > deadline:
                return Result(check.id, check.description, "SKIP", "BLOCKED: deactivation not signalled in time")
            time.sleep(5)
        try:
            success = self.verify_deactivated()
        except Blocked as error:
            return Result(check.id, check.description, "SKIP", "BLOCKED: " + str(error))
        except (OSError, ValueError, http.client.HTTPException):
            return Result(check.id, check.description, "FAIL", "Transport/configuration failure (details withheld)")
        self.deactivation = "Verified: temporary accounts refused after deactivation" if success else "FAILED"
        return Result(check.id, check.description, "PASS" if success else "FAIL",
                      "Observed expected boundary" if success else "Expected boundary not observed",
                      {**self.last_observation, "condition_satisfied": bool(success)})

    def spoof_login(self, header):
        # Do not generate failures to reach a threshold. TV1 must provision a
        # known prelocked disposable fixture; make only one attempt per header.
        if header in self.spoof_attempted:
            raise Blocked("This prelocked header probe was already attempted")
        fixture = self.config.get("fixtures", {})
        credentials = self.config.get("accounts", {}).get("LOCKED")
        if (not self.mutations or fixture.get("isolated") is not True
                or fixture.get("prelocked_account_confirmed") is not True or not credentials):
            raise Blocked("TV1 must supply a confirmed prelocked disposable fixture; no brute force performed")
        username, password = (os.environ.get(credentials[k], "") for k in ("username_env", "password_env"))
        if not username.startswith("dast_") or not password:
            raise Blocked("Prelocked fixture credentials are unavailable")
        session = {"cookies": SimpleCookie()}
        login_path = self.config.get("login_path", "/accounts/login/")
        page = self.request("GET", login_path, session=session)
        form = next((f for f in Forms(page.body).forms if "csrfmiddlewaretoken" in f["fields"]), None)
        if not form:
            raise Blocked("Real login CSRF form unavailable")
        self.spoof_attempted.add(header)
        response = self.request("POST", login_path, session=session,
                                headers={"Referer": self.config["origin"] + login_path, header: "192.0.2.99"},
                                data={"username": username, "password": password,
                                      "csrfmiddlewaretoken": form["fields"]["csrfmiddlewaretoken"]})
        return response.status == 200 and self.request("GET", "/cart/", session=session).status == 302

    @staticmethod
    def session_value(session):
        return next((v.value for k, v in session["cookies"].items() if k.endswith("sessionid")), "")

    def post(self, target, data=None, *, alias="A", csrf=True):
        session = self.login(alias)
        page = self.request("GET", "/cart/", session=session)
        form = next((f for f in Forms(page.body).forms if "csrfmiddlewaretoken" in f["fields"]), None)
        if not form:
            raise Blocked("CSRF form missing from real cart template")
        body = dict(data or {})
        if csrf:
            body["csrfmiddlewaretoken"] = form["fields"]["csrfmiddlewaretoken"]
        return self.request("POST", target, data=body, session=session,
                            headers={"Referer": self.config["origin"] + "/cart/"})

    def fixtures(self):
        fixtures = self.config.get("fixtures", {})
        if (not self.mutations or fixtures.get("isolated") is not True
                or fixtures.get("disposable_product") is not True
                or not isinstance(fixtures.get("product_id"), int) or isinstance(fixtures.get("product_id"), bool)
                or not 1 <= fixtures["product_id"] <= 2**63 - 1):
            raise Blocked("Mutations require explicit isolated/disposable fixtures and --allow-mutations")
        return fixtures

    def add(self):
        fixtures = self.fixtures()
        if self.item_id:
            return
        page = self.request("GET", "/cart/", session=self.login("A"))
        if any(
            re.fullmatch(
                r"/cart/items/[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}/remove/",
                f["action"],
            )
            for f in Forms(page.body).forms
        ):
            raise Blocked("Fixture A cart is not empty; refusing to modify existing data")
        self.cleanup = "BLOCKED: test cart may require manual cleanup"
        response = self.post("/cart/add/", {"product_id": fixtures["product_id"], "quantity": 1})
        if response.status != 302:
            raise Blocked("Could not add designated fixture product")
        page = self.request("GET", "/cart/", session=self.login("A"))
        ids = [
            m.group(1)
            for f in Forms(page.body).forms
            if (
                m := re.fullmatch(
                    r"/cart/items/([0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})/remove/",
                    f["action"],
                )
            )
        ]
        if len(ids) != 1:
            raise Blocked("Cannot identify sole test cart item for safe cleanup")
        self.item_id = ids[0]

    def checkout(self):
        if self.order_id:
            return
        self.add()
        review = self.request("GET", "/checkout/", session=self.login("A"))
        form = next((f["fields"] for f in Forms(review.body).forms if "checkout_key" in f["fields"]), {})
        self.key = form.get("checkout_key")
        if not self.key:
            raise Blocked("Real checkout key is missing")
        # The supplied price/total must never select the amount charged.
        data = {"checkout_key": self.key, "price": "0", "total": "0", "quantity": "100"}
        if form.get("cart_version"):
            data["cart_version"] = form["cart_version"]
        response = self.post("/checkout/place/", data)
        match = re.fullmatch(
            r"/checkout/receipt/([0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})/",
            response.header("Location"),
        )
        if response.status != 303 or not match:
            raise Blocked("Checkout not confirmed; retry/manual reconciliation must use the same key")
        self.order_id = match.group(1)
        self.cleanup = "BLOCKED: test Order must be cancelled"

    def static_check(self, name):
        target = self.config.get("static_path")
        if not target:
            raise Blocked("TV4 must supply a real static asset path")
        value = self.request("GET", target)
        csp = value.header("Content-Security-Policy").lower()
        return value.status == 200 and {
            "static_nosniff": value.header("X-Content-Type-Options").lower() == "nosniff",
            "static_csp": "default-src 'none'" in csp,
            "static_frame": value.header("X-Frame-Options").upper() == "DENY",
            "static_corp": value.header("Cross-Origin-Resource-Policy").lower() == "same-origin",
        }[name]

    def header_check(self, name):
        response = self.home()
        # Evidence must describe the response that was judged, not the previous request.
        self.last_observation = {"method": "GET", "status_code": response.status, "body_bytes": len(response.body)}
        csp = response.header("Content-Security-Policy").lower()
        directives = {parts[0]: parts[1:] for section in csp.split(";") if (parts := section.strip().split())}
        hsts = response.header("Strict-Transport-Security").lower()
        policies = response.header("Permissions-Policy").lower()
        if name.startswith("static_"):
            return self.static_check(name)
        if name == "server_version":
            return not re.search(r"[0-9/]", response.header("Server"))
        rules = {
            "hsts": bool((m := re.search(r"max-age=(\d+)", hsts)) and int(m[1]) >= 31536000),
            "hsts_subdomains": "includesubdomains" in hsts,
            "frame": response.header("X-Frame-Options").upper() == "DENY",
            "nosniff": response.header("X-Content-Type-Options").lower() == "nosniff",
            "referrer": response.header("Referrer-Policy").lower() == "same-origin",
            "coop": response.header("Cross-Origin-Opener-Policy").lower() == "same-origin",
            "coep": response.header("Cross-Origin-Embedder-Policy").lower() == "require-corp",
            "corp": response.header("Cross-Origin-Resource-Policy").lower() == "same-origin",
            "camera": bool(re.search(r"camera\s*=\s*\(\s*\)", policies)),
            "microphone": bool(re.search(r"microphone\s*=\s*\(\s*\)", policies)),
            "geolocation": bool(re.search(r"geolocation\s*=\s*\(\s*\)", policies)),
            "cache": "no-store" in response.header("Cache-Control").lower(),
            "robots": "noindex" in response.header("X-Robots-Tag").lower(),
            "csp_default": directives.get("default-src") == ["'self'"],
            "csp_script": bool(directives.get("script-src")) and not {"'unsafe-inline'", "'unsafe-eval'", "*"}.intersection(directives["script-src"]),
            "csp_style": bool(directives.get("style-src")) and "'unsafe-inline'" not in directives["style-src"],
            "csp_object": directives.get("object-src") == ["'none'"],
            "csp_base": directives.get("base-uri") in (["'none'"], ["'self'"]),
            "csp_form": directives.get("form-action") == ["'self'"],
        }
        return rules[name]

    def perform(self, check):
        action, value = check.action, check.value
        if action == "home":
            return self.home().status == 200
        if action == "header":
            return self.header_check(value)
        if action == "legacy_tls":
            self.home()  # Positive control before attempting legacy protocol.
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)
                context = ssl.create_default_context()
                context.minimum_version = context.maximum_version = getattr(ssl.TLSVersion, value)
                try:
                    # OpenSSL 3 drops TLS 1.0/1.1 ciphers at the default level, so the client
                    # would fail before the server can answer. Level 0 lets the server decide.
                    context.set_ciphers("DEFAULT:@SECLEVEL=0")
                except ssl.SSLError:
                    pass
            try:
                self.request("GET", "/", context=context)
            except ssl.SSLError as error:
                # Local OpenSSL lacking legacy ciphers is NOT server rejection.
                if getattr(error, "reason", None) not in {"TLSV1_ALERT_PROTOCOL_VERSION", "UNSUPPORTED_PROTOCOL"}:
                    raise Blocked("Cannot prove server rejection of legacy TLS with this client") from error
                if getattr(error, "reason", None) == "UNSUPPORTED_PROTOCOL":
                    raise Blocked("Local TLS protocol support unavailable") from error
                return True
            return False
        if action == "upgrade":
            response = self.request("GET", "/", plain=True)
            return response.status in (301, 302, 307, 308) and response.header("Location") == self.config["origin"] + "/"
        if action == "anonymous":
            response = self.request("GET", "/" + value + "/")
            destination = urlsplit(response.header("Location"))
            return response.status == 302 and not destination.netloc and destination.path == self.config.get("login_path", "/accounts/login/")
        if action == "login":
            self.login(value)
            return True
        if action == "rotation":
            session = self.login("A")
            if not session["before"]:
                raise Blocked("No pre-login session cookie: fixation rotation not observable")
            return (bool(self.session_value(session)) and self.session_value(session) != session["before"]
                    and self.planted_session_rejected(session))
        if action == "spoof_login":
            return self.spoof_login(value)
        if action == "spoof_ip":
            return self.spoof_ip(value)
        if action == "cookie":
            cookies = self.login("A")["cookies"]
            pairs = [(k, v) for k, v in cookies.items() if k.endswith("sessionid")]
            if len(pairs) != 1:
                raise Blocked("Cannot identify the real session cookie")
            name, cookie = pairs[0]
            return {"Secure": bool(cookie["secure"]), "HttpOnly": bool(cookie["httponly"]),
                    "SameSite": cookie["samesite"].lower() == "strict",
                    "HostPrefix": name.startswith("__Host-") and cookie["path"] == "/" and not cookie["domain"] and bool(cookie["secure"])}[value]
        if action in {"logout", "cleanup"}:
            # Logout is last: it must not invalidate the session before business probes.
            if action == "cleanup":
                raise Blocked("Team must deactivate the temporary accounts first (run with --register-accounts "
                              "and --await-cleanup-file)")
            response = self.post(self.config.get("logout_path", "/accounts/logout/"))
            return response.status == 302 and self.request("GET", "/orders/", session=self.sessions["A"]).status == 302
        if action == "logout_method":
            return self.request("GET", self.config.get("logout_path", "/accounts/logout/"), session=self.login("A")).status == 405
        if action == "csrf":
            if "{order}" in value:
                self.checkout()
                value = value.replace("{order}", self.order_id)
            if "{item}" in value:
                self.add()
                value = value.replace("{item}", self.item_id)
            return self.post("/" + value + "/", csrf=False).status == 403
        if action == "quantity":
            fixtures = self.fixtures()
            return self.post("/cart/add/", {"product_id": fixtures["product_id"], "quantity": value}).status == 400
        if action == "bad_id":
            return self.request("GET", "/checkout/receipt/" + value.replace(" ", "%20") + "/", session=self.login("A")).status == 404
        if action.startswith("search_"):
            target = self.config.get("catalog_path")
            if not target:
                raise Blocked("TV4 must supply the real catalog search path")
            payload = {"search_xss": '<script>alert("tv3-dast")</script>', "search_sql": "' OR '1'='1", "search_long": "x" * 101}[action]
            response = self.request("GET", target + "?" + urlencode({"q": payload}))
            return response.status in ((200, 400) if action == "search_long" else (200,)) and b"Traceback" not in response.body and (action != "search_xss" or payload.encode() not in response.body)
        if action == "method":
            return self.request("GET", value, session=self.login("A")).status == 405
        if action == "cancel_method":
            self.checkout()
            return self.request("GET", f"/orders/{self.order_id}/cancel/", session=self.login("A")).status == 405
        if action == "trace":
            return self.request("TRACE", "/").status in (403, 405)
        if action == "host":
            response = self.request("GET", "/", headers={"Host": "unapproved.invalid"})
            return response.status in (400, 404, 421) and b"Traceback" not in response.body and b"/san-pham/" not in response.body
        if action == "sensitive":
            response = self.request("GET", value)
            return response.status in (400, 403, 404) and b"Traceback" not in response.body and b"root:x:" not in response.body
        if action == "add":
            self.add()
            self.last_observation = {"fixture_cart_item_identified": bool(self.item_id)}
            return True
        if action in {"idor_item", "idor_item_remove"}:
            self.add()
            if action == "idor_item_remove":
                return self.post(f"/cart/items/{self.item_id}/remove/", alias="B").status == 404
            return self.post(f"/cart/items/{self.item_id}/quantity/", {"quantity": 1}, alias="B").status == 404
        self.checkout()
        if action == "own_order":
            return self.request("GET", f"/orders/{self.order_id}/", session=self.login("A")).status == 200
        if action == "idor_read":
            return self.request("GET", f"/orders/{self.order_id}/", session=self.login("B")).status == 404
        if action == "idor_cancel":
            return self.post(f"/orders/{self.order_id}/cancel/", alias="B").status == 404
        if action == "idor_receipt":
            return self.request("GET", f"/checkout/receipt/{self.order_id}/", session=self.login("B")).status == 404
        if action == "server_total":
            expected = self.config.get("fixtures", {}).get("expected_total")
            if not isinstance(expected, str) or not re.fullmatch(r"[0-9]{1,10}\.00", expected):
                raise Blocked("Need an exact integer-VND fixture total")
            response = self.request("GET", f"/checkout/receipt/{self.order_id}/", session=self.login("A"))
            observed = Forms(response.body).order_total
            if observed is None:
                raise Blocked("Receipt needs a data-order-total marker; text occurrence does not prove total")
            return response.status == 200 and observed == expected
        if action == "replay":
            response = self.post("/checkout/place/", {"checkout_key": self.key})
            return response.status == 303 and response.header("Location") == f"/checkout/receipt/{self.order_id}/"
        if action in {"cancel", "cancel_again"}:
            response = self.post(f"/orders/{self.order_id}/cancel/")
            if response.status == 303:
                self.cleanup = "Order cancellation acknowledged; stock/audit need DB verification by TV5"
            return response.status == 303 and response.header("Location") == f"/orders/{self.order_id}/"
        raise ValueError("Unknown check action")

    def run(self, *, dry_run=True):
        results = []
        # Item IDOR and item CSRF before checkout (checkout empties the cart);
        # logout after all stateful probes; account cleanup verification last.
        def phase(check):
            if check.action == "cleanup":
                return 3
            if check.action == "logout":
                return 2
            if check.action in {"idor_item", "idor_item_remove"} or "{item}" in check.value:
                return 0
            return 1
        ordered = sorted(checks(), key=phase)
        for check in ordered:
            if check.action == "cleanup" and not dry_run and self.config.get("await_cleanup_file"):
                results.append(self.await_cleanup(check))
                continue
            if dry_run:
                results.append(Result(check.id, check.description, "SKIP", "DRY-RUN: no requests sent"))
                continue
            try:
                success = self.perform(check)
                results.append(Result(check.id, check.description, "PASS" if success else "FAIL",
                                      "Observed expected boundary" if success else "Expected boundary not observed",
                                      {**self.last_observation, "condition_satisfied": bool(success),
                                       "requests_so_far": getattr(self.transport, "count", 0)}))
            except Blocked as error:
                results.append(Result(check.id, check.description, "SKIP", "BLOCKED: " + str(error)))
            except (OSError, ValueError, http.client.HTTPException):
                # Exceptions can carry URLs, headers or credentials. Never serialize them.
                results.append(Result(check.id, check.description, "FAIL", "Transport/configuration failure (details withheld)"))
        # Recover only our one explicitly created item/order; no delete-all cart.
        if not dry_run and self.item_id and not self.order_id:
            try:
                response = self.post(f"/cart/items/{self.item_id}/remove/")
                self.cleanup = "Test item removed" if response.status == 302 else "BLOCKED: test item removal not confirmed"
            except (Blocked, OSError, ValueError, http.client.HTTPException):
                self.cleanup = "BLOCKED: test item cleanup not confirmed"
        if not dry_run and self.order_id and self.cleanup.startswith("BLOCKED"):
            try:
                response = self.post(f"/orders/{self.order_id}/cancel/")
                if response.status == 303:
                    self.cleanup = "Test Order cancellation acknowledged; DB verification remains with TV5"
            except (Blocked, OSError, ValueError, http.client.HTTPException):
                self.cleanup = "BLOCKED: test Order cancellation not confirmed"
        return {"schema": 1, "origin": self.config["origin"], "dry_run": dry_run,
                "timestamp": datetime.now(timezone.utc).isoformat(), "checks": [asdict(row) for row in results],
                "counts": {state: sum(r.status == state for r in results) for state in ("PASS", "FAIL", "SKIP")},
                "cleanup": self.cleanup, "account_deactivation": self.deactivation,
                "temporary_accounts": {"count": len(self.generated), "prefix": "dast_" if self.generated else ""},
                "limitations": ["HTTP observations do not prove stock, Audit DB, MySQL grants or concurrency",
                                "Temporary accounts are deactivated by the team's job, never deleted"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--confirm-staging")
    parser.add_argument("--allow-mutations", action="store_true")
    parser.add_argument("--register-accounts", action="store_true",
                        help="register two temporary dast_ customers (needs --allow-mutations)")
    parser.add_argument("--await-cleanup-file", type=Path,
                        help="after the checks, wait for this file, then verify the accounts are deactivated")
    args = parser.parse_args(argv)
    if args.dry_run and args.execute:
        parser.error("Choose dry-run or execute, not both")
    if args.register_accounts and not args.allow_mutations:
        parser.error("--register-accounts needs --allow-mutations")
    try:
        config = validate_config(json.loads(args.config.read_text(encoding="utf-8")))
        config["register_accounts"] = bool(args.register_accounts)
        if args.await_cleanup_file:
            config["await_cleanup_file"] = str(args.await_cleanup_file)
        dry_run = not args.execute
        if not dry_run and args.confirm_staging != config["origin"]:
            raise ValueError("--confirm-staging must match the exact authorized origin")
        scanner = Scanner(config, None if dry_run else Transport(config), mutations=args.allow_mutations)
        report = scanner.run(dry_run=dry_run)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (ValueError, KeyError, OSError, Blocked):
        parser.error("Invalid/blocked staging configuration; no sensitive details printed")
    for row in report["checks"]:
        print(row["id"], row["status"], row["description"], "-", row["reason"])
    # Only 0 FAIL and 0 SKIP is a complete DAST PASS (exit 0).
    if dry_run:
        return 0
    return 1 if report["counts"]["FAIL"] else (2 if report["counts"]["SKIP"] else 0)


if __name__ == "__main__":
    raise SystemExit(main())
