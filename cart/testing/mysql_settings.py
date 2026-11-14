"""Opt-in local MySQL 8.4 tests; TV5 provisions the isolated server and TLS CA.

Use CART_MYSQL_TEST_ONLY=1, DB_HOST=127.0.0.1 (or ::1),
DB_NAME=cart_tv3_bootstrap, DB_USER=cart_tv3_test and test credentials.
The runner creates/drops test_cart_tv3, never cart_tv3_bootstrap.
Loopback does not attest server identity: never forward it to production/Azure.
"""
import os

from django.core.exceptions import ImproperlyConfigured

from config.settings.database import mysql_from_env

from .settings import *  # noqa: F403


_test_env = dict(os.environ)
_test_database = "test_cart_tv3"
_bootstrap_database = _test_env.get("DB_NAME", "")
if _test_env.get("CART_MYSQL_TEST_ONLY") != "1":
    raise ImproperlyConfigured("Cart MySQL tests require CART_MYSQL_TEST_ONLY=1.")
if _bootstrap_database.strip().casefold() == _test_database.casefold():
    raise ImproperlyConfigured("Bootstrap and test database names must be distinct.")
if _bootstrap_database != "cart_tv3_bootstrap":
    raise ImproperlyConfigured("Cart tests require DB_NAME=cart_tv3_bootstrap.")
if _test_env.get("DB_HOST") not in {"127.0.0.1", "::1"}:
    raise ImproperlyConfigured("Cart tests require a numeric loopback host: 127.0.0.1 or ::1.")
if _test_env.get("DB_USER") != "cart_tv3_test":
    raise ImproperlyConfigured("Cart tests require the dedicated account cart_tv3_test.")
DATABASES = {"default": mysql_from_env(_test_env)}
DATABASES["default"]["TEST"] = {"NAME": _test_database}
