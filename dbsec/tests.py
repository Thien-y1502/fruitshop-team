import io
import os
from unittest import mock

from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings

from config.settings.database import field_encryption_key, mysql_from_env
from dbsec.crypto import DecryptionError, decrypt_text, encrypt_text
from dbsec.privileges import APPEND_ONLY, FORBIDDEN, READ_ONLY, privileges_for, runtime_grants

GOOD_ENV = {
    "DB_HOST": "db.example.mysql.database.azure.com",
    "DB_NAME": "shop",
    "DB_USER": "shop_app",
    "DB_PASSWORD": "p" * 32,
}


class CryptoTests(SimpleTestCase):
    def test_round_trip_and_ciphertext_hides_value(self):
        token = encrypt_text("JBSWY3DPEHPK3PXP")
        self.assertNotIn("JBSWY3DPEHPK3PXP", token)
        self.assertEqual(decrypt_text(token), "JBSWY3DPEHPK3PXP")

    def test_same_value_encrypts_differently(self):
        self.assertNotEqual(encrypt_text("x"), encrypt_text("x"))

    def test_modified_ciphertext_is_rejected(self):
        token = encrypt_text("secret")
        tampered = token[:-6] + ("A" if token[-6] != "A" else "B") + token[-5:]
        with self.assertRaises(DecryptionError):
            decrypt_text(tampered)

    def test_wrong_key_is_rejected(self):
        token = encrypt_text("secret")
        with override_settings(FIELD_ENCRYPTION_KEY=Fernet.generate_key().decode()):
            with self.assertRaises(DecryptionError):
                decrypt_text(token)


class PrivilegePolicyTests(SimpleTestCase):
    def test_history_tables_are_append_only(self):
        for table in APPEND_ONLY:
            self.assertEqual(privileges_for(table), ("SELECT", "INSERT"))

    def test_migration_tables_are_read_only(self):
        for table in READ_ONLY:
            self.assertEqual(privileges_for(table), ("SELECT",))

    def test_users_and_orders_cannot_be_deleted(self):
        self.assertNotIn("DELETE", privileges_for("auth_user"))
        self.assertNotIn("DELETE", privileges_for("orders_order"))

    def test_new_tables_get_dml_only(self):
        self.assertEqual(privileges_for("some_future_table"), ("SELECT", "INSERT", "UPDATE", "DELETE"))

    def test_policy_never_contains_ddl_or_admin_privileges(self):
        tables = ["auth_user", "cart_cart", "audit_auditevent", "django_migrations", "x_y"]
        for privs in runtime_grants(tables).values():
            self.assertFalse(FORBIDDEN.intersection(privs))


class GrantCommandTests(TestCase):
    def test_dry_run_covers_every_table_without_ddl(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"DB_APP_USER": "shop_app", "DB_NAME": "shop"}):
            call_command("grant_runtime_privileges", "--dry-run", stdout=out)
        sql = out.getvalue()
        self.assertIn("GRANT SELECT, INSERT ON", sql)  # append-only tables exist (django_admin_log)
        self.assertIn("`django_migrations` TO 'shop_app'@'%'", sql)
        for word in (" ALL ON", "CREATE", "DROP", "ALTER", "WITH GRANT OPTION"):
            grants = [line for line in sql.splitlines() if line.startswith("GRANT")]
            self.assertFalse(any(word in line for line in grants), word)

    def test_rejects_unsafe_account_names(self):
        with mock.patch.dict(os.environ, {"DB_APP_USER": "x'; DROP TABLE y; --", "DB_NAME": "shop"}):
            with self.assertRaises(Exception):
                call_command("grant_runtime_privileges", "--dry-run", stdout=io.StringIO())


class DatabaseSettingsTests(SimpleTestCase):
    def test_safe_configuration_uses_verified_tls(self):
        cfg = mysql_from_env(GOOD_ENV)
        self.assertEqual(cfg["OPTIONS"]["ssl_mode"], "VERIFY_IDENTITY")
        self.assertIn("STRICT_TRANS_TABLES", cfg["OPTIONS"]["init_command"])

    def test_refuses_admin_accounts(self):
        for user in ("root", "Admin", "azure_superuser"):
            with self.subTest(user=user), self.assertRaises(ImproperlyConfigured):
                mysql_from_env({**GOOD_ENV, "DB_USER": user})

    def test_refuses_short_password_and_missing_values(self):
        with self.assertRaises(ImproperlyConfigured):
            mysql_from_env({**GOOD_ENV, "DB_PASSWORD": "short"})
        with self.assertRaises(ImproperlyConfigured):
            mysql_from_env({k: v for k, v in GOOD_ENV.items() if k != "DB_HOST"})

    def test_encryption_key_must_be_a_fernet_key(self):
        with self.assertRaises(ImproperlyConfigured):
            field_encryption_key({"FIELD_ENCRYPTION_KEY": "too-short"})
        key = Fernet.generate_key().decode()
        self.assertEqual(field_encryption_key({"FIELD_ENCRYPTION_KEY": key}), key)
