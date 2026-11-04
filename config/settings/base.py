import os
from pathlib import Path

from .admin_security import admin_url_from_env

BASE_DIR = Path(__file__).resolve().parents[2]

INSTALLED_APPS = [
    "config.admin_site.SecureAdminConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core",
    "dbsec",
    "mfa.apps.MFAConfig",
    "accounts",
    "audit",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    }
]

LANGUAGE_CODE = "vi"
TIME_ZONE = "Asia/Ho_Chi_Minh"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

ADMIN_URL = admin_url_from_env()
TOTP_ENROLLMENT_ENABLED = os.environ.get("TOTP_ENROLLMENT_ENABLED", "0") == "1"
SESSION_COOKIE_AGE = 1800
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Strict"
AUTHENTICATION_BACKENDS = ["mfa.backends.StaffMFAAuthenticationBackend"]

# Shared by Django's admin creation/change/reset forms and createsuperuser.
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "mfa.validators.MaximumLengthValidator", "OPTIONS": {"max_length": 128}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"security_event": {"format": "%(levelname)s %(name)s %(message)s"}},
    "handlers": {
        "security_console": {
            "class": "logging.StreamHandler",
            "level": "INFO",
            "formatter": "security_event",
        },
    },
    "loggers": {
        "security.mfa": {"handlers": ["security_console"], "level": "INFO", "propagate": False},
    },
}

# TV1 - Authentication and Brute Force Protection

# Maximum failed attempts per IP and username

# Maximum failed attempts across usernames from one IP

# Time window for counting failed attempts (minutes)

# Temporary lockout duration (minutes)

# Customer authentication routes
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "accounts:dashboard"

# BEGIN TV1 SECURITY HARDENING 2026
# Account-wide throttle works across changing IPs. No app-wide IP lockout.
import os as _tv1_os
TV1_IDENTITY_MAX_FAILURES = 5
TV1_FAILURE_WINDOW_MINUTES = 15
TV1_LOCKOUT_MINUTES = 15
TV1_REGISTRATION_MAX_ATTEMPTS = 3
TV1_REGISTRATION_WINDOW_MINUTES = 30
TV1_REGISTRATION_LOCKOUT_MINUTES = 30
# Only explicit ingress/gateway CIDRs approved by TV4; blank means ignore XFF.
TV1_TRUSTED_PROXY_CIDRS = tuple(
    s.strip() for s in _tv1_os.environ.get("TV1_TRUSTED_PROXY_CIDRS", "").split(",") if s.strip()
)
TV1_TURNSTILE_SITE_KEY = _tv1_os.environ.get("TV1_TURNSTILE_SITE_KEY", "")
TV1_TURNSTILE_SECRET_KEY = _tv1_os.environ.get("TV1_TURNSTILE_SECRET_KEY", "")
TV1_TURNSTILE_EXPECTED_HOSTNAME = _tv1_os.environ.get("TV1_TURNSTILE_EXPECTED_HOSTNAME", "")
TV1_REQUIRE_TURNSTILE = _tv1_os.environ.get("TV1_REQUIRE_TURNSTILE", "0") == "1"
TV1_PUBLIC_BASE_URL = _tv1_os.environ.get("TV1_PUBLIC_BASE_URL", "")
TV1_VERIFICATION_EMAIL_READY = _tv1_os.environ.get("TV1_VERIFICATION_EMAIL_READY", "0") == "1"
# END TV1 SECURITY HARDENING 2026
