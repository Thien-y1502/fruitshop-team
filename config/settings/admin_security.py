import os
import re
from ipaddress import ip_network

from django.core.exceptions import ImproperlyConfigured


def trusted_proxy_cidrs_from_env(environ=None):
    env = os.environ if environ is None else environ
    values = [value.strip() for value in env.get("DJANGO_TRUSTED_PROXY_CIDRS", "").split(",") if value.strip()]
    try:
        networks = [ip_network(value) for value in values]
    except ValueError as exc:
        raise ImproperlyConfigured("DJANGO_TRUSTED_PROXY_CIDRS must contain valid IP networks") from exc
    if any(network.prefixlen == 0 for network in networks):
        raise ImproperlyConfigured("Do not trust every address as a reverse proxy")
    return [str(network) for network in networks]


def admin_url_from_env(environ=None, *, production=False):
    env = os.environ if environ is None else environ
    value = env.get("DJANGO_ADMIN_URL", "" if production else "quan-tri-noi-bo/")
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}/", value) or value.lower() == "admin/":
        raise ImproperlyConfigured("DJANGO_ADMIN_URL must be a private 8-64 character path ending in / (not admin/)")
    return value
