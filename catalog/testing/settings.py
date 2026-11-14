from config.settings.dev import *  # noqa: F403


INSTALLED_APPS = [*INSTALLED_APPS, "catalog.apps.CatalogConfig"]  # noqa: F405
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
        "TEST": {"NAME": ":memory:"},
    }
}
TEST_RUNNER = "catalog.testing.runner.CatalogTestRunner"
