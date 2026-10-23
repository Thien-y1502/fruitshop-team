"""Review probes: assert required behavior without changing application code.

Run: .venv/Scripts/python.exe docs/review-tv2/probe_checks.py
Historical failures are in probe-results.txt; all six probes must pass after fixes.
The normal suite also covers the fixes in mfa/tests_regressions.py.
All database operations use Django's isolated SQLite test database.
"""
import importlib
import io
import logging
import os
from pathlib import Path
import sys
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings.dev"

import django

django.setup()

from django.contrib import admin
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase
from django.test.runner import DiscoverRunner
from django.urls import reverse

from mfa.events import record_event
from mfa.management.commands.set_staff_role import ROLE_PERMISSIONS
from mfa.shop_admin import OrderItemInline
from mfa.tests import MFATestBase, NOW, PASSWORD, SECRET
from mfa.totp import totp


class AuthenticationReviewProbes(MFATestBase):
    def test_01_whitespace_must_not_bypass_account_lock(self):
        with mock.patch("mfa.totp.time.time", return_value=NOW):
            for _ in range(5):
                self.do_login("000000")
            normal = self.do_login(totp(SECRET))
            self.assertEqual(normal.status_code, 200, "Control: the plain username must be locked")
            alias = self.do_login(totp(SECRET), username=" staff ")
        self.assertEqual(alias.status_code, 200,
                         "Adding whitespace bypassed the locked account; the response redirected after login")

    def test_02_default_logging_must_emit_security_event(self):
        logger = logging.getLogger("security.mfa")
        output = io.StringIO()
        handler = logging.StreamHandler(output)
        logger.addHandler(handler)
        try:
            record_event(None, "mfa_review_probe")
        finally:
            logger.removeHandler(handler)
        self.assertIn("mfa_review_probe", output.getvalue(),
                      "INFO security events are suppressed by the effective default logging level")

    def test_03_own_password_change_must_be_audited(self):
        self.verified_login()
        with mock.patch("mfa.events.record_event") as event:
            response = self.client.post(reverse("admin:password_change"), {
                "old_password": PASSWORD,
                "new_password1": "A-new-passphrase!67391",
                "new_password2": "A-new-passphrase!67391",
            })
        self.assertEqual(response.status_code, 302)
        self.assertTrue(event.called, "The admin's own password change did not emit a TV2 audit event")

    def test_04_password_change_must_reject_overlong_password(self):
        self.verified_login()
        response = self.client.post(reverse("admin:password_change"), {
            "old_password": PASSWORD, "new_password1": "x" * 129, "new_password2": "x" * 129,
        })
        self.assertEqual(response.status_code, 200,
                         "Admin accepted a 129-character password which the MFA login form rejects")

    def test_05_order_role_must_allow_reading_order_items(self):
        from types import SimpleNamespace

        permissions = ROLE_PERMISSIONS["orders"]
        user = SimpleNamespace(has_perm=lambda permission: permission in permissions)
        opts = SimpleNamespace(app_label="orders", model_name="orderitem", auto_created=False,
                               verbose_name="Dòng đơn", verbose_name_plural="Dòng đơn")
        model = type("ReviewOrderItem", (), {"_meta": opts})
        inline_class = type("ReviewOrderItemInline", (OrderItemInline,), {"model": model})
        inline = inline_class(model, admin.site)
        request = SimpleNamespace(user=user)
        self.assertTrue(inline.has_view_or_change_permission(request),
                        "The orders role lacks orders.view_orderitem, so Django hides the read-only inline")


class ProductionReviewProbes(SimpleTestCase):
    def test_06_production_must_refuse_short_secret(self):
        env = {
            "DJANGO_SECRET_KEY": "short",
            "DJANGO_ALLOWED_HOSTS": "shop.example.test",
            "DJANGO_ADMIN_URL": "private-console-2345/",
            "DB_HOST": "db.example.test", "DB_NAME": "shop", "DB_USER": "shop_app",
            "DB_PASSWORD": "x" * 32,
            "FIELD_ENCRYPTION_KEY": "ZGV2LW9ubHktZmllbGQta2V5LW5vdC1hLXNlY3JldCE=",
        }
        with mock.patch.dict(os.environ, env), self.assertRaises(ImproperlyConfigured,
                msg="Production accepts a SECRET_KEY shorter than the required 50 characters"):
            module = importlib.import_module("config.settings.production")
            importlib.reload(module)


if __name__ == "__main__":
    sys.exit(DiscoverRunner(verbosity=2, interactive=False).run_tests(["__main__"]))
