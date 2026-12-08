# Minimal production settings. TV4 hardens the web part (SR-15 → SR-18); database part lives in database.py (TV5).
import os

from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .database import field_encryption_key, mysql_from_env
from .admin_security import (
    admin_hosts_from_env,
    admin_url_from_env,
    edge_proxy_secret_from_env,
    is_valid_hostname,
    trusted_proxy_cidrs_from_env,
)

DEBUG = False
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if len(SECRET_KEY) < 50:
    raise ImproperlyConfigured("DJANGO_SECRET_KEY must contain at least 50 characters (SR-17)")

# TV4 - SR-17: Validate production hosts

raw_hosts = os.environ.get("DJANGO_ALLOWED_HOSTS", "")

ALLOWED_HOSTS = [
    host.strip()
    for host in raw_hosts.split(",")
]

for host in ALLOWED_HOSTS:
    if not is_valid_hostname(host):
        raise ImproperlyConfigured(
            "DJANGO_ALLOWED_HOSTS contains an invalid host (SR-17)"
        )


# TV4 - SR-17: HTTPS-only CSRF trusted origins

raw_origins = os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS")

if raw_origins is None:
    CSRF_TRUSTED_ORIGINS = [
        f"https://{host}" for host in ALLOWED_HOSTS
    ]
else:
    CSRF_TRUSTED_ORIGINS = [
        origin.strip()
        for origin in raw_origins.split(",")
    ]

for origin in CSRF_TRUSTED_ORIGINS:
    try:
        parsed = urlsplit(origin)

        valid = (
            parsed.scheme == "https"
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and not parsed.path
            and not parsed.query
            and not parsed.fragment
            and "*" not in parsed.netloc
            and not any(c.isspace() for c in origin)
        )

        # Also validate an optional port.
        _ = parsed.port

    except ValueError as exc:
        raise ImproperlyConfigured(
            "Invalid CSRF trusted origin (SR-17)"
        ) from exc

    if not valid:
        raise ImproperlyConfigured(
            "CSRF trusted origins must use HTTPS (SR-17)"
        )

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
# Ingress already redirects HTTP; this is the second layer. The platform health probe uses plain HTTP.
SECURE_SSL_REDIRECT = True
SECURE_REDIRECT_EXEMPT = [r"^healthz$"]

# SR-06: behind the ingress the client IP is only trusted from the configured proxy ranges.
TRUSTED_PROXY_CIDRS = trusted_proxy_cidrs_from_env()
if not TRUSTED_PROXY_CIDRS:
    raise ImproperlyConfigured("DJANGO_TRUSTED_PROXY_CIDRS must list the ingress proxy ranges (SR-06)")

DATABASES = {"default": mysql_from_env()}
FIELD_ENCRYPTION_KEY = field_encryption_key()
ADMIN_URL = admin_url_from_env(production=True)
ADMIN_HOSTS = admin_hosts_from_env()
if ADMIN_HOSTS:
    allowed_hosts_lower = {host.lower() for host in ALLOWED_HOSTS}
    if any(host not in allowed_hosts_lower for host in ADMIN_HOSTS):
        raise ImproperlyConfigured(
            "Every host in DJANGO_ADMIN_HOSTS must also appear in DJANGO_ALLOWED_HOSTS"
        )
EDGE_PROXY_SECRET = edge_proxy_secret_from_env()
SESSION_COOKIE_NAME = "__Host-sessionid"
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

# HSTS preload needs the registrable apex domain; the staging host is a platform subdomain.
SILENCED_SYSTEM_CHECKS = ["security.W021"]
