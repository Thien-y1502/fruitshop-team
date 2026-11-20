import os
from pathlib import Path

from .admin_security import admin_url_from_env, trusted_proxy_cidrs_from_env

from core.security_headers import add_static_security_headers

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
    "catalog.apps.CatalogConfig",
    "cart.apps.CartConfig",
    "orders.apps.OrdersConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",

    # TV4 - SR-16
    "core.middleware.SecurityHeadersMiddleware",
    "core.middleware.RequestLimitsMiddleware",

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
TRUSTED_PROXY_CIDRS = trusted_proxy_cidrs_from_env()
SESSION_COOKIE_AGE = 1800
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Strict"
AUTHENTICATION_BACKENDS = ["mfa.backends.StaffMFAAuthenticationBackend"]


# TV4 - SR-18: Resource limits

DATA_UPLOAD_MAX_MEMORY_SIZE = 256 * 1024
DATA_UPLOAD_MAX_NUMBER_FIELDS = 500
DATA_UPLOAD_MAX_NUMBER_FILES = 0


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
        "security.mfa": {
            "handlers": ["security_console"],
            "level": "INFO",
            "propagate": False,
        },
        "security.orders": {
            "handlers": ["security_console"],
            "level": "INFO",
            "propagate": False,
        },
},

}

# TV1 - Authentication and Brute Force Protection

# Maximum failed attempts per IP and username
TV1_IDENTITY_MAX_FAILURES = 5

# Maximum failed attempts across usernames from one IP
TV1_IP_MAX_FAILURES = 20

# Time window for counting failed attempts (minutes)
TV1_FAILURE_WINDOW_MINUTES = 15

# Temporary lockout duration (minutes)
TV1_LOCKOUT_MINUTES = 15

# Customer authentication routes
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "accounts:dashboard"

# TV4 - SR-03: Custom CSRF failure page
CSRF_FAILURE_VIEW = "core.views.csrf_failure"

# TV4 - SR-16: Static file security

WHITENOISE_ADD_HEADERS_FUNCTION = add_static_security_headers

# This project serves static assets from the same origin.
WHITENOISE_ALLOW_ALL_ORIGINS = False
