"""MySQL configuration guards only: no server connections or database DDL."""
import copy
import importlib.util
import os
from unittest import mock

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

from config.settings import dev
from config.settings.database import mysql_from_env


class CatalogMySQLSettingsTests(SimpleTestCase):
    def setUp(self):
        self.env = {
            "CATALOG_MYSQL_TEST_ONLY": "1",
            "DB_HOST": "127.0.0.1",
            "DB_PORT": "3307",
            "DB_NAME": "catalog_tv3_bootstrap",
            "DB_USER": "catalog_tv3_test",
            "DB_PASSWORD": "test-only-password-" * 2,
            "DB_SSL_CA": "test-ca.pem",
        }
        # Block even attempted connections/DNS; guard tests remain offline.
        for target in (
            "socket.create_connection",
            "socket.getaddrinfo",
            "django.db.backends.base.base.BaseDatabaseWrapper.ensure_connection",
        ):
            guard = self.enterContext(mock.patch(target, side_effect=AssertionError("Network/DB access is forbidden")))
            self.addCleanup(guard.assert_not_called)

    def load_settings(self, env):
        # Execute a fresh module without replacing the active Django settings or
        # relying on import caching (also works when this is the active module).
        spec = importlib.util.find_spec("catalog.testing.mysql_settings")
        module = importlib.util.module_from_spec(spec)
        with mock.patch.dict(os.environ, env, clear=True):
            spec.loader.exec_module(module)
        return module

    def assert_rejected(self, env, message=None):
        with self.assertRaises(ImproperlyConfigured) as caught:
            self.load_settings(env)
        if message:
            self.assertIn(message, str(caught.exception))
        self.assertNotIn(self.env["DB_PASSWORD"], str(caught.exception))

    def test_valid_config_separates_bootstrap_and_test_database(self):
        with mock.patch("config.settings.database.mysql_from_env", wraps=mysql_from_env) as builder:
            module = self.load_settings(self.env)
        builder.assert_called_once_with(self.env)
        database = module.DATABASES["default"]
        self.assertEqual(database["ENGINE"], "django.db.backends.mysql")
        self.assertEqual(database["NAME"], "catalog_tv3_bootstrap")
        self.assertEqual(database["TEST"]["NAME"], "test_catalog_tv3")
        self.assertNotEqual(database["NAME"].casefold(), database["TEST"]["NAME"].casefold())
        self.assertEqual(database["HOST"], "127.0.0.1")
        self.assertEqual(database["PORT"], "3307")
        self.assertEqual(database["USER"], "catalog_tv3_test")
        self.assertEqual(database["OPTIONS"]["ssl_mode"], "VERIFY_IDENTITY")
        self.assertEqual(database["OPTIONS"]["ssl"]["ca"], "test-ca.pem")
        self.assertIn("STRICT_TRANS_TABLES", database["OPTIONS"]["init_command"])

    def test_numeric_ipv6_loopback_is_allowed(self):
        module = self.load_settings({**self.env, "DB_HOST": "::1"})
        self.assertEqual(module.DATABASES["default"]["HOST"], "::1")

    def test_missing_opt_in_is_rejected(self):
        env = dict(self.env)
        del env["CATALOG_MYSQL_TEST_ONLY"]
        self.assert_rejected(env, "CATALOG_MYSQL_TEST_ONLY=1")

    def test_opt_in_must_be_exact(self):
        for value in ("", "0", "true", "yes", "1 "):
            with self.subTest(value=value):
                self.assert_rejected({**self.env, "CATALOG_MYSQL_TEST_ONLY": value})

    def test_missing_bootstrap_database_is_rejected(self):
        env = dict(self.env)
        del env["DB_NAME"]
        self.assert_rejected(env, "DB_NAME=catalog_tv3_bootstrap")

    def test_duplicate_database_names_are_rejected_case_insensitively(self):
        for value in ("test_catalog_tv3", "TEST_CATALOG_TV3", " test_catalog_tv3 "):
            with self.subTest(value=value):
                self.assert_rejected({**self.env, "DB_NAME": value}, "must be distinct")

    def test_application_and_other_bootstrap_databases_are_rejected(self):
        for value in ("fruitshop", "production", "mysql", "", " catalog_tv3_bootstrap", "CATALOG_TV3_BOOTSTRAP"):
            with self.subTest(value=value):
                self.assert_rejected({**self.env, "DB_NAME": value})

    def test_remote_hosts_aliases_and_azure_variants_are_rejected(self):
        for host in (
            "shop.mysql.database.azure.com", "SHOP.MYSQL.DATABASE.AZURE.COM.",
            "shop.privatelink.mysql.database.azure.com", "production.internal",
            "mysql-test.example.com", "10.0.0.4", "192.0.2.1", "2001:db8::1",
            "localhost", "127.0.0.1.production.internal", "127.0.0.1:3306",
            "127.1", "2130706433", "", " 127.0.0.1", "/var/run/mysql.sock",
        ):
            with self.subTest(host=host):
                self.assert_rejected({**self.env, "DB_HOST": host}, "numeric loopback host")
        env = dict(self.env)
        del env["DB_HOST"]
        self.assert_rejected(env, "numeric loopback host")

    def test_runtime_admin_and_other_accounts_are_rejected(self):
        for user in ("fruitshop_team_app", "root", "admin", "azure_superuser", "other_user", "", "CATALOG_TV3_TEST"):
            with self.subTest(user=user):
                self.assert_rejected({**self.env, "DB_USER": user}, "dedicated account")
        env = dict(self.env)
        del env["DB_USER"]
        self.assert_rejected(env, "dedicated account")

    def test_missing_or_short_password_is_rejected_by_shared_builder(self):
        env = dict(self.env)
        del env["DB_PASSWORD"]
        self.assert_rejected(env)
        self.assert_rejected({**self.env, "DB_PASSWORD": "short"})

    def test_unsafe_config_is_rejected_before_shared_builder(self):
        for changes in (
            {"CATALOG_MYSQL_TEST_ONLY": "0"}, {"DB_NAME": "test_catalog_tv3"},
            {"DB_NAME": "production"}, {"DB_HOST": "production.internal"},
            {"DB_USER": "fruitshop_team_app"},
        ):
            with self.subTest(changes=changes):
                with mock.patch("config.settings.database.mysql_from_env") as builder:
                    self.assert_rejected({**self.env, **changes})
                builder.assert_not_called()

    def test_loading_test_config_does_not_mutate_shared_settings_or_environment(self):
        active_database = copy.deepcopy(settings.DATABASES)
        shared_database = copy.deepcopy(dev.DATABASES)
        environment = dict(os.environ)
        self.load_settings(self.env)
        self.assertEqual(settings.DATABASES, active_database)
        self.assertEqual(dev.DATABASES, shared_database)
        self.assertEqual(dict(os.environ), environment)

    def test_repeated_loads_do_not_reuse_previous_configuration(self):
        first = self.load_settings(self.env)
        second = self.load_settings({**self.env, "DB_PORT": "3308"})
        self.assertEqual(first.DATABASES["default"]["PORT"], "3307")
        self.assertEqual(second.DATABASES["default"]["PORT"], "3308")
