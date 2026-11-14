"""Explicitly selected isolated MySQL lifecycle tests; no network on import.

Loopback may be a tunnel. TV5 must attest this is a disposable local instance.
The guard is an allowlist, not production server identification by DNS suffix.
"""
import os

from django.core.exceptions import ImproperlyConfigured
from config.settings.database import mysql_from_env

from .lifecycle_settings import *  # noqa: F403

_test_env = dict(os.environ)
_test_name = "test_orders_tv3"
if _test_env.get("ORDERS_MYSQL_TEST_ONLY") != "1":
    raise ImproperlyConfigured("Orders tests require ORDERS_MYSQL_TEST_ONLY=1.")
if _test_env.get("DB_NAME", "").strip().casefold() == _test_name.casefold():
    raise ImproperlyConfigured("Bootstrap and test database names must be distinct.")
if _test_env.get("DB_NAME") != "orders_tv3_bootstrap":
    raise ImproperlyConfigured("Orders tests require DB_NAME=orders_tv3_bootstrap.")
if _test_env.get("DB_HOST") not in {"127.0.0.1", "::1"}:
    raise ImproperlyConfigured("Orders tests require a numeric loopback host.")
if _test_env.get("DB_USER") != "orders_tv3_test":
    raise ImproperlyConfigured("Orders tests require the dedicated account orders_tv3_test.")
DATABASES = {"default": mysql_from_env(_test_env)}
DATABASES["default"]["TEST"] = {"NAME": _test_name}
