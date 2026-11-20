"""Production database settings (owned by TV5). Refuses to start with an unsafe configuration."""
import os

from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured

ADMIN_NAMES = {"root", "admin", "administrator", "azure_superuser", "mysql.sys", "mysql.session"}
CA_BUNDLE = "/etc/ssl/certs/ca-certificates.crt"


def mysql_from_env(env=os.environ):
    missing = [k for k in ("DB_HOST", "DB_NAME", "DB_USER", "DB_PASSWORD") if not env.get(k)]
    if missing:
        raise ImproperlyConfigured(f"missing database settings: {', '.join(missing)}")
    if env["DB_USER"].strip().lower() in ADMIN_NAMES:
        raise ImproperlyConfigured("the application must not connect as an administrative account (DR-01)")
    if len(env["DB_PASSWORD"]) < 20:
        raise ImproperlyConfigured("DB_PASSWORD must be at least 20 characters (DR-01)")
    return {
        "ENGINE": "django.db.backends.mysql",
        "HOST": env["DB_HOST"],
        "PORT": env.get("DB_PORT", "3306"),
        "NAME": env["DB_NAME"],
        "USER": env["DB_USER"],
        "PASSWORD": env["DB_PASSWORD"],
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {
            "charset": "utf8mb4",
            "isolation_level": "read committed",
            "init_command": "SET sql_mode='STRICT_TRANS_TABLES,ERROR_FOR_DIVISION_BY_ZERO,NO_ENGINE_SUBSTITUTION'",
            # TLS with certificate + hostname verification (DR-10)
            "ssl_mode": "VERIFY_IDENTITY",
            "ssl": {"ca": env.get("DB_SSL_CA", CA_BUNDLE)},
        },
    }


def field_encryption_key(env=os.environ):
    key = env.get("FIELD_ENCRYPTION_KEY", "")
    if len(key) != 44:
        raise ImproperlyConfigured("FIELD_ENCRYPTION_KEY must be a 32-byte url-safe base64 Fernet key (DR-10)")
    try:
        Fernet(key.encode())
    except (ValueError, TypeError) as exc:
        raise ImproperlyConfigured("FIELD_ENCRYPTION_KEY must be a valid Fernet key (DR-10)") from exc
    return key
