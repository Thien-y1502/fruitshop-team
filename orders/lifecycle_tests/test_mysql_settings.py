"""Offline only: settings import must never invoke network, DNS or a DB."""
import copy
import importlib.util
import os
from unittest import mock

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from orders.testing import settings as checkout_settings
from config.settings.database import mysql_from_env


class LifecycleMySQLSettingsTests(SimpleTestCase):
    def setUp(self):
        self.env = {
            "ORDERS_MYSQL_TEST_ONLY": "1", "DB_HOST": "127.0.0.1", "DB_PORT": "3307",
            "DB_NAME": "orders_tv3_bootstrap", "DB_USER": "orders_tv3_test",
            "DB_PASSWORD": "isolated-test-password-123", "DB_SSL_CA": "test-ca.pem",
        }
        for target in ("socket.create_connection", "socket.getaddrinfo", "django.db.backends.base.base.BaseDatabaseWrapper.ensure_connection"):
            guard = self.enterContext(mock.patch(target, side_effect=AssertionError("Network/DB forbidden")))
            self.addCleanup(guard.assert_not_called)

    def load(self, env):
        spec = importlib.util.find_spec("orders.testing.lifecycle_mysql_settings")
        module = importlib.util.module_from_spec(spec)
        with mock.patch.dict(os.environ, env, clear=True):
            spec.loader.exec_module(module)
        return module

    def test_valid_isolated_names_runner_and_tls(self):
        with mock.patch("config.settings.database.mysql_from_env", wraps=mysql_from_env) as builder:
            config = self.load(self.env)
        builder.assert_called_once_with(self.env)
        db = config.DATABASES["default"]
        self.assertEqual((db["NAME"], db["TEST"]["NAME"]), ("orders_tv3_bootstrap", "test_orders_tv3"))
        self.assertEqual(db["ENGINE"], "django.db.backends.mysql")
        self.assertEqual(db["OPTIONS"]["ssl_mode"], "VERIFY_IDENTITY")
        self.assertEqual(db["OPTIONS"]["ssl"]["ca"], "test-ca.pem")
        self.assertIn("STRICT_TRANS_TABLES", db["OPTIONS"]["init_command"])
        self.assertEqual(config.TEST_RUNNER, "orders.testing.lifecycle_runner.OrdersTestRunner")
        self.assertEqual(config.ROOT_URLCONF, "orders.testing.lifecycle_urls")

    def test_ipv6_is_allowed(self):
        self.assertEqual(self.load({**self.env, "DB_HOST": "::1"}).DATABASES["default"]["HOST"], "::1")

    def test_guard_rejects_missing_wrong_optin_names_host_or_account_before_builder(self):
        values = {
            "ORDERS_MYSQL_TEST_ONLY": (None, "", "0", "true", "1 "),
            "DB_NAME": (None, "production", "test_orders_tv3", " TEST_ORDERS_TV3 ", "ORDERS_TV3_BOOTSTRAP"),
            "DB_HOST": (None, "localhost", "production.internal", "shop.mysql.database.azure.com",
                        "private.mysql.internal", "10.0.0.5", "192.0.2.1", "127.1", "2130706433", "127.0.0.1.prod", "::ffff:127.0.0.1", " 127.0.0.1"),
            "DB_USER": (None, "root", "fruitshop_team_app", "admin", "ORDERS_TV3_TEST"),
        }
        for key, choices in values.items():
            for value in choices:
                env = {**self.env, key: value}
                if value is None:
                    del env[key]
                with self.subTest(key=key, value=value), mock.patch("config.settings.database.mysql_from_env") as builder:
                    with self.assertRaises(ImproperlyConfigured) as caught:
                        self.load(env)
                    self.assertNotIn(self.env["DB_PASSWORD"], str(caught.exception))
                    builder.assert_not_called()

    def test_short_missing_password_fail_in_shared_builder(self):
        for changes in ({"DB_PASSWORD": ""}, {"DB_PASSWORD": "short"}):
            with self.subTest(changes=changes), self.assertRaises(ImproperlyConfigured):
                self.load({**self.env, **changes})

    def test_import_keeps_old_settings_and_environment_unchanged(self):
        active = copy.deepcopy(settings.DATABASES)
        old = copy.deepcopy(checkout_settings.DATABASES)
        templates = copy.deepcopy(checkout_settings.TEMPLATES)
        environment = dict(os.environ)
        first = self.load(self.env)
        second = self.load({**self.env, "DB_PORT": "3308"})
        self.assertEqual(first.DATABASES["default"]["PORT"], "3307")
        self.assertEqual(second.DATABASES["default"]["PORT"], "3308")
        self.assertEqual(settings.DATABASES, active)
        self.assertEqual(checkout_settings.DATABASES, old)
        self.assertEqual(checkout_settings.TEMPLATES, templates)
        self.assertEqual(dict(os.environ), environment)
