"""Offline MySQL guard probes; neither DB connections nor DNS are allowed."""
import copy
import importlib.util
import os
from unittest import mock

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from config.settings import dev
from config.settings.database import mysql_from_env


class CartMySQLSettingsTests(SimpleTestCase):
    def setUp(self):
        self.env = {
            "CART_MYSQL_TEST_ONLY": "1", "DB_HOST": "127.0.0.1", "DB_PORT": "3307",
            "DB_NAME": "cart_tv3_bootstrap", "DB_USER": "cart_tv3_test",
            "DB_PASSWORD": "test-only-password-" * 2, "DB_SSL_CA": "test-ca.pem",
        }
        for target in (
            "socket.create_connection", "socket.getaddrinfo",
            "django.db.backends.base.base.BaseDatabaseWrapper.ensure_connection",
        ):
            guard = self.enterContext(mock.patch(target, side_effect=AssertionError("Network/DB access forbidden")))
            self.addCleanup(guard.assert_not_called)

    def load_settings(self, env):
        spec = importlib.util.find_spec("cart.testing.mysql_settings")
        module = importlib.util.module_from_spec(spec)
        with mock.patch.dict(os.environ, env, clear=True):
            spec.loader.exec_module(module)
        return module

    def reject(self, env, message=None):
        with self.assertRaises(ImproperlyConfigured) as caught:
            self.load_settings(env)
        if message:
            self.assertIn(message, str(caught.exception))
        self.assertNotIn(self.env["DB_PASSWORD"], str(caught.exception))

    def test_valid_config_uses_distinct_schemas_and_shared_tls_policy(self):
        with mock.patch("config.settings.database.mysql_from_env", wraps=mysql_from_env) as builder:
            database = self.load_settings(self.env).DATABASES["default"]
        builder.assert_called_once_with(self.env)
        self.assertEqual(database["ENGINE"], "django.db.backends.mysql")
        self.assertEqual(database["NAME"], "cart_tv3_bootstrap")
        self.assertEqual(database["TEST"]["NAME"], "test_cart_tv3")
        self.assertNotEqual(database["NAME"].casefold(), database["TEST"]["NAME"].casefold())
        self.assertEqual(database["HOST"], "127.0.0.1")
        self.assertEqual(database["PORT"], "3307")
        self.assertEqual(database["USER"], "cart_tv3_test")
        self.assertEqual(database["OPTIONS"]["ssl_mode"], "VERIFY_IDENTITY")
        self.assertEqual(database["OPTIONS"]["ssl"]["ca"], "test-ca.pem")
        self.assertIn("STRICT_TRANS_TABLES", database["OPTIONS"]["init_command"])

    def test_ipv6_loopback_is_allowed(self):
        self.assertEqual(self.load_settings({**self.env, "DB_HOST": "::1"}).DATABASES["default"]["HOST"], "::1")

    def test_missing_or_inexact_opt_in_is_rejected(self):
        env = dict(self.env)
        del env["CART_MYSQL_TEST_ONLY"]
        self.reject(env)
        for value in ("", "0", "true", "yes", "1 "):
            with self.subTest(value=value):
                self.reject({**self.env, "CART_MYSQL_TEST_ONLY": value})

    def test_duplicate_names_rejected_case_insensitively(self):
        for value in ("test_cart_tv3", "TEST_CART_TV3", " test_cart_tv3 "):
            with self.subTest(value=value):
                self.reject({**self.env, "DB_NAME": value}, "must be distinct")

    def test_missing_and_application_bootstrap_names_rejected(self):
        env = dict(self.env)
        del env["DB_NAME"]
        self.reject(env)
        for value in ("", "fruitshop", "production", "mysql", "catalog_tv3_bootstrap", "CART_TV3_BOOTSTRAP"):
            with self.subTest(value=value):
                self.reject({**self.env, "DB_NAME": value})

    def test_all_hostnames_and_remote_ips_rejected_not_just_azure_suffix(self):
        for host in (
            "shop.mysql.database.azure.com", "SHOP.MYSQL.DATABASE.AZURE.COM.",
            "shop.privatelink.mysql.database.azure.com", "production.internal", "test.example.com",
            "10.0.0.4", "192.0.2.1", "2001:db8::1", "localhost", "127.1", "2130706433",
            "127.0.0.1.production.internal", "127.0.0.1:3306", " 127.0.0.1", "", "/tmp/mysql.sock",  # nosec B108 # Rejected DB_HOST test input; not used as a file path.
        ):
            with self.subTest(host=host):
                self.reject({**self.env, "DB_HOST": host}, "numeric loopback")
        env = dict(self.env)
        del env["DB_HOST"]
        self.reject(env)

    def test_runtime_admin_and_other_users_rejected(self):
        for user in ("fruitshop_team_app", "root", "admin", "catalog_tv3_test", "other", "", "CART_TV3_TEST"):
            with self.subTest(user=user):
                self.reject({**self.env, "DB_USER": user}, "dedicated account")
        env = dict(self.env)
        del env["DB_USER"]
        self.reject(env)

    def test_missing_or_short_password_rejected(self):
        env = dict(self.env)
        del env["DB_PASSWORD"]
        self.reject(env)
        self.reject({**self.env, "DB_PASSWORD": "short"})

    def test_bad_guard_inputs_fail_before_shared_builder(self):
        for changes in (
            {"CART_MYSQL_TEST_ONLY": "0"}, {"DB_NAME": "test_cart_tv3"},
            {"DB_NAME": "production"}, {"DB_HOST": "production.internal"},
            {"DB_USER": "fruitshop_team_app"},
        ):
            with self.subTest(changes=changes), mock.patch("config.settings.database.mysql_from_env") as builder:
                self.reject({**self.env, **changes})
                builder.assert_not_called()

    def test_loading_isolated_config_does_not_mutate_settings_or_environment(self):
        active = copy.deepcopy(settings.DATABASES)
        shared = copy.deepcopy(dev.DATABASES)
        environment = dict(os.environ)
        first = self.load_settings(self.env)
        second = self.load_settings({**self.env, "DB_PORT": "3308"})
        self.assertEqual(first.DATABASES["default"]["PORT"], "3307")
        self.assertEqual(second.DATABASES["default"]["PORT"], "3308")
        self.assertEqual(settings.DATABASES, active)
        self.assertEqual(dev.DATABASES, shared)
        self.assertEqual(dict(os.environ), environment)
