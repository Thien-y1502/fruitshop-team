
import base64
import os
import subprocess
import sys
from pathlib import Path

from django.test import SimpleTestCase


class TV4ProductionSettingsTests(SimpleTestCase):

    def load_production(self, **overrides):
        env = os.environ.copy()

        # Fake values exclusively for automated testing.
        env.update({
            "DJANGO_SETTINGS_MODULE":
                "config.settings.production",
            "DJANGO_SECRET_KEY": "s" * 60,
            "DJANGO_ALLOWED_HOSTS": "shop.example.com",
            "DJANGO_ADMIN_URL": "secureadmin123/",
            "DB_HOST": "db.example.com",
            "DB_NAME": "fruitshop",
            "DB_USER": "fruitapp",
            "DB_PASSWORD": "p" * 32,
            "FIELD_ENCRYPTION_KEY":
                base64.urlsafe_b64encode(b"x" * 32).decode(),
            "DJANGO_TRUSTED_PROXY_CIDRS": "100.100.0.0/17",
        })

        env.pop("DJANGO_CSRF_TRUSTED_ORIGINS", None)

        for key, value in overrides.items():
            if value is None:
                env.pop(key, None)
            else:
                env[key] = value

        root = Path(__file__).resolve().parents[1]

        return subprocess.run(
            [
                sys.executable,
                "-c",
                "import config.settings.production",
            ],
            env=env,
            cwd=root,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )

    def test_valid_production_configuration(self):
        result = self.load_production()
        self.assertEqual(
            result.returncode, 0, result.stderr
        )

    def test_missing_allowed_hosts_rejected(self):
        result = self.load_production(
            DJANGO_ALLOWED_HOSTS=None
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            "ImproperlyConfigured", result.stderr
        )

    def test_wildcard_allowed_hosts_rejected(self):
        result = self.load_production(
            DJANGO_ALLOWED_HOSTS="*"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            "ImproperlyConfigured", result.stderr
        )

    def test_http_csrf_origin_rejected(self):
        result = self.load_production(
            DJANGO_CSRF_TRUSTED_ORIGINS=
                "http://shop.example.com"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            "ImproperlyConfigured", result.stderr
        )

    def test_short_secret_key_rejected(self):
        result = self.load_production(
            DJANGO_SECRET_KEY="short"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            "ImproperlyConfigured", result.stderr
        )

    def test_missing_encryption_key_rejected(self):
        result = self.load_production(
            FIELD_ENCRYPTION_KEY=None
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            "ImproperlyConfigured", result.stderr
        )

    def test_missing_trusted_proxy_ranges_refused(self):
        result = self.load_production(DJANGO_TRUSTED_PROXY_CIDRS=None)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("DJANGO_TRUSTED_PROXY_CIDRS", result.stderr)

    def test_trust_everything_refused(self):
        result = self.load_production(DJANGO_TRUSTED_PROXY_CIDRS="0.0.0.0/0")
        self.assertNotEqual(result.returncode, 0)

    def test_invalid_fernet_key_refused(self):
        result = self.load_production(FIELD_ENCRYPTION_KEY="x" * 44)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Fernet", result.stderr)

    def test_admin_hosts_must_be_in_allowed_hosts(self):
        result = self.load_production(
            DJANGO_ALLOWED_HOSTS="shop.example.com",
            DJANGO_ADMIN_HOSTS="ops.example.com",
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ImproperlyConfigured", result.stderr)

    def test_valid_admin_hosts_in_allowed_hosts(self):
        result = self.load_production(
            DJANGO_ALLOWED_HOSTS="shop.example.com,ops.example.com",
            DJANGO_ADMIN_HOSTS="ops.example.com",
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_invalid_admin_hosts_rejected(self):
        for bad_host in ("*.example.com", ".example.com", "bad..example.com", "ops.example.com:8000"):
            with self.subTest(bad_host=bad_host):
                result = self.load_production(
                    DJANGO_ALLOWED_HOSTS="shop.example.com",
                    DJANGO_ADMIN_HOSTS=bad_host,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("ImproperlyConfigured", result.stderr)

    def test_short_edge_proxy_header_value_rejected(self):
        result = self.load_production(DJANGO_EDGE_PROXY_SECRET="too-short")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ImproperlyConfigured", result.stderr)

    def test_valid_edge_proxy_header_value_accepted(self):
        result = self.load_production(DJANGO_EDGE_PROXY_SECRET="e" * 40)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_empty_edge_proxy_and_admin_hosts_accepted(self):
        result = self.load_production(
            DJANGO_ADMIN_HOSTS="",
            DJANGO_EDGE_PROXY_SECRET="",
        )
        self.assertEqual(result.returncode, 0, result.stderr)

