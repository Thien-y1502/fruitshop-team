"""Opt-in MySQL tests on a local instance provisioned by TV5.

Required: CATALOG_MYSQL_TEST_ONLY=1, DB_HOST=127.0.0.1 (or ::1),
DB_NAME=catalog_tv3_bootstrap, DB_USER=catalog_tv3_test and test credentials/TLS CA.
The runner creates/drops test_catalog_tv3, never catalog_tv3_bootstrap.
Loopback is an endpoint restriction, not proof of server identity: do not forward
this endpoint to a production/Azure server. TV5 must verify the local instance.
"""
import os

from django.core.exceptions import ImproperlyConfigured

from config.settings.database import mysql_from_env

from .settings import *  # noqa: F403


_test_env = dict(os.environ)
_test_database = "test_catalog_tv3"
_bootstrap_database = _test_env.get("DB_NAME", "")

if _test_env.get("CATALOG_MYSQL_TEST_ONLY") != "1":
    raise ImproperlyConfigured("MySQL Catalog tests require CATALOG_MYSQL_TEST_ONLY=1.")
if _bootstrap_database.strip().casefold() == _test_database.casefold():
    raise ImproperlyConfigured("Bootstrap and test database names must be distinct.")
if _bootstrap_database != "catalog_tv3_bootstrap":
    raise ImproperlyConfigured("Catalog tests require DB_NAME=catalog_tv3_bootstrap.")
# Deny all hostnames and remote IPs, including custom aliases for production.
# No DNS lookup or suffix-based classification is needed.
if _test_env.get("DB_HOST") not in {"127.0.0.1", "::1"}:
    raise ImproperlyConfigured("Catalog tests require a numeric loopback host: 127.0.0.1 or ::1.")
if _test_env.get("DB_USER") != "catalog_tv3_test":
    raise ImproperlyConfigured("Catalog tests require the dedicated account catalog_tv3_test.")

DATABASES = {"default": mysql_from_env(_test_env)}
DATABASES["default"]["TEST"] = {"NAME": _test_database}
