import os
import re

from django.core.exceptions import ImproperlyConfigured


def admin_url_from_env(environ=None, *, production=False):
    env = os.environ if environ is None else environ
    value = env.get("DJANGO_ADMIN_URL", "" if production else "quan-tri-noi-bo/")
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}/", value) or value.lower() == "admin/":
        raise ImproperlyConfigured("DJANGO_ADMIN_URL must be a private 8-64 character path ending in / (not admin/)")
    return value
