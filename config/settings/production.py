# Minimal production settings. TV4 hardens the web part (SR-15 → SR-18); database part lives in database.py (TV5).
import os

from .base import *  # noqa: F403
from .database import field_encryption_key, mysql_from_env

DEBUG = False
SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
ALLOWED_HOSTS = os.environ["DJANGO_ALLOWED_HOSTS"].split(",")
CSRF_TRUSTED_ORIGINS = [f"https://{host}" for host in ALLOWED_HOSTS]
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

DATABASES = {"default": mysql_from_env()}
FIELD_ENCRYPTION_KEY = field_encryption_key()
