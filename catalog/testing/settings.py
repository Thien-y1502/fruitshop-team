from config.settings.dev import *  # noqa: F403


INSTALLED_APPS = list(INSTALLED_APPS)  # noqa: F405
if not any(app == "catalog" or app.startswith("catalog.") for app in INSTALLED_APPS):
    INSTALLED_APPS.append("catalog.apps.CatalogConfig")
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
        "TEST": {"NAME": ":memory:"},
    }
}
TEST_RUNNER = "catalog.testing.runner.CatalogTestRunner"
