"""Regression coverage for the five issues found in the independent TV2 review."""
import importlib.util
import io
import logging
import os
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.test import SimpleTestCase
from django.urls import reverse

from mfa.events import record_event
from mfa.management.commands.set_staff_role import ROLE_PERMISSIONS
from mfa.services import MFA_SESSION_KEY
from mfa.shop_admin import OrderItemInline
from mfa.tests import MFATestBase, PASSWORD


def sample_password(length):
    return ("Fruit-Test!7x" * 12)[:length]


class LoggingRegressionTests(SimpleTestCase):
    def test_security_events_are_emitted_without_overriding_logger_level(self):
        logger = logging.getLogger("security.mfa")
        output = io.StringIO()
        handler = logging.StreamHandler(output)
        logger.addHandler(handler)

        try:
            with mock.patch("audit.services.record_event"):
                record_event(None, "mfa_logging_regression")
        finally:
            logger.removeHandler(handler)

        self.assertIn("event=mfa_logging_regression", output.getvalue())
        self.assertIn("actor_id=None", output.getvalue())


class PasswordRegressionTests(MFATestBase):
    def change_password(self, password, old_password=PASSWORD):
        return self.client.post(reverse("admin:password_change"), {
            "old_password": old_password,
            "new_password1": password,
            "new_password2": password,
        })

    def test_successful_own_password_change_emits_one_audit_event(self):
        self.verified_login()
        with mock.patch("mfa.events.record_event") as event:
            response = self.change_password(sample_password(30))
        self.assertEqual(response.status_code, 302)
        event.assert_called_once_with(mock.ANY, "admin_password_changed", "User", self.staff.pk, request=mock.ANY)
        self.assertEqual(event.call_args.args[0].pk, self.staff.pk)
        self.staff.refresh_from_db()
        self.assertTrue(self.staff.check_password(sample_password(30)))

    def test_invalid_old_password_does_not_change_password_or_emit_event(self):
        self.verified_login()
        with mock.patch("mfa.events.record_event") as event:
            response = self.change_password(sample_password(30), old_password="Incorrect-old-password!6")
        self.assertEqual(response.status_code, 200)
        event.assert_not_called()
        self.staff.refresh_from_db()
        self.assertTrue(self.staff.check_password(PASSWORD))
        self.assertIn(MFA_SESSION_KEY, self.client.session)

    def test_own_password_change_rejects_out_of_range_lengths(self):
        self.verified_login()
        for length in (11, 129):
            with self.subTest(length=length):
                with mock.patch("mfa.events.record_event") as event:
                    response = self.change_password(sample_password(length))
                self.assertEqual(response.status_code, 200)
                event.assert_not_called()
                self.staff.refresh_from_db()
                self.assertTrue(self.staff.check_password(PASSWORD))

    def test_password_change_revokes_mfa_then_max_length_password_can_login(self):
        self.verified_login()
        password = sample_password(128)
        self.assertEqual(self.change_password(password).status_code, 302)
        self.assertNotIn(MFA_SESSION_KEY, self.client.session)
        self.assertEqual(self.client.get(self.index_url).status_code, 302)
        self.assertEqual(self.do_login(password=password).status_code, 302)
        self.assertEqual(self.client.get(self.index_url).status_code, 200)

    def test_admin_creation_rejects_out_of_range_passwords(self):
        self.verified_login(self.superuser)
        for length in (11, 129):
            with self.subTest(length=length):
                password = sample_password(length)
                response = self.client.post(reverse("admin:auth_user_add"), {
                    "username": "review_new_user", "password1": password, "password2": password,
                    "usable_password": "true", "_save": "Lưu",
                })
                self.assertEqual(response.status_code, 200)
                self.assertFalse(get_user_model().objects.filter(username="review_new_user").exists())

    def test_admin_reset_rejects_out_of_range_passwords(self):
        self.verified_login(self.superuser)
        for length in (11, 129):
            with self.subTest(length=length):
                password = sample_password(length)
                response = self.client.post(reverse("admin:auth_user_password_change", args=[self.customer.pk]), {
                    "password1": password, "password2": password, "usable_password": "true",
                })
                self.assertEqual(response.status_code, 200)
                self.customer.refresh_from_db()
                self.assertTrue(self.customer.check_password(PASSWORD))

    def test_reset_form_accepts_boundaries_and_rejects_outside_them(self):
        for length, expected in ((11, False), (12, True), (128, True), (129, False)):
            with self.subTest(length=length):
                password = sample_password(length)
                form = SetPasswordForm(self.customer, {
                    "new_password1": password, "new_password2": password,
                })
                self.assertEqual(form.is_valid(), expected, form.errors.as_text())

    def test_shared_policy_rejects_common_and_numeric_passwords(self):
        for password in ("1234567890123456", "password1234"):
            with self.subTest(password=password), self.assertRaises(ValidationError):
                validate_password(password, self.customer)


class OrderInlineRegressionTests(SimpleTestCase):
    def inline_for_role(self, role):
        opts = SimpleNamespace(app_label="orders", model_name="orderitem", auto_created=False,
                               verbose_name="Dòng đơn", verbose_name_plural="Dòng đơn")
        model = type("ReviewOrderItem", (), {"_meta": opts})
        inline_class = type("ReviewOrderItemInline", (OrderItemInline,), {"model": model})
        request = SimpleNamespace(user=SimpleNamespace(has_perm=lambda perm: perm in ROLE_PERMISSIONS[role]))
        return inline_class(model, admin.site), request

    def test_order_roles_can_read_but_cannot_mutate_order_items(self):
        for role in ("orders", "manager"):
            with self.subTest(role=role):
                inline, request = self.inline_for_role(role)
                self.assertTrue(inline.has_view_or_change_permission(request))
                self.assertFalse(inline.has_add_permission(request))
                self.assertFalse(inline.has_change_permission(request))
                self.assertFalse(inline.has_delete_permission(request))

    def test_unrelated_roles_cannot_read_order_items(self):
        for role in ("support", "inventory"):
            with self.subTest(role=role):
                inline, request = self.inline_for_role(role)
                self.assertFalse(inline.has_view_or_change_permission(request))


class ProductionSecretRegressionTests(SimpleTestCase):
    def load_settings(self, secret):
        env = {
            "DJANGO_ALLOWED_HOSTS": "shop.example.test", "DJANGO_ADMIN_URL": "private-console-2345/",
            "DB_HOST": "db.example.test", "DB_NAME": "shop", "DB_USER": "shop_app",
            "DB_PASSWORD": "x" * 32,
            "FIELD_ENCRYPTION_KEY": "ZGV2LW9ubHktZmllbGQta2V5LW5vdC1hLXNlY3JldCE=",
            "DJANGO_TRUSTED_PROXY_CIDRS": "100.100.0.0/17",
        }
        if secret is not None:
            env["DJANGO_SECRET_KEY"] = secret
        path = Path(__file__).resolve().parents[1] / "config/settings/production.py"
        spec = importlib.util.spec_from_file_location("config.settings._review_production", path)
        module = importlib.util.module_from_spec(spec)
        with mock.patch.dict(os.environ, env, clear=True):
            spec.loader.exec_module(module)
        return module

    def test_missing_or_short_secret_fails_closed_without_revealing_value(self):
        for secret in (None, "short", "x" * 49):
            with self.subTest(length=len(secret) if secret else 0):
                with self.assertRaises(ImproperlyConfigured) as raised:
                    self.load_settings(secret)
                self.assertIn("DJANGO_SECRET_KEY", str(raised.exception))
                if secret:
                    self.assertNotIn(secret, str(raised.exception))

    def test_fifty_character_secret_is_accepted(self):
        module = self.load_settings("x" * 50)
        self.assertFalse(module.DEBUG)
        self.assertEqual(len(module.SECRET_KEY), 50)
