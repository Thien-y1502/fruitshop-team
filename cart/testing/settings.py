import copy

from config.settings.dev import *  # noqa: F403


INSTALLED_APPS = list(INSTALLED_APPS)  # noqa: F405
for _label in ("catalog", "cart"):
    if not any(app == _label or app.startswith(_label + ".") for app in INSTALLED_APPS):
        INSTALLED_APPS.append(f"{_label}.apps.{_label.title()}Config")
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:",
        "TEST": {"NAME": ":memory:"},
    }
}
ROOT_URLCONF = "cart.testing.urls"
LOGIN_URL = "/accounts/login/"  # Redirect contract only; no fake login endpoint.
TEST_RUNNER = "cart.testing.runner.CartTestRunner"

# Contract fixture only. The production cart/detail.html belongs to TV4.
TEMPLATES = copy.deepcopy(TEMPLATES)  # noqa: F405
TEMPLATES[0]["APP_DIRS"] = False
TEMPLATES[0]["OPTIONS"]["loaders"] = [
    ("django.template.loaders.locmem.Loader", {
        "cart/detail.html": """<!doctype html><html lang="vi"><body>
        <form method="post">{% csrf_token %}{{ form.as_p }}</form>
        {% for line in snapshot.items %}<div data-item="{{ line.item_id }}">
        {{ line.name }} {{ line.quantity }} {{ line.unit_price }} {{ line.line_total }}
        {% for issue in line.issues %}{{ issue }}{% endfor %}</div>{% endfor %}
        <p>{{ snapshot.total }}</p></body></html>""",
    }),
    "django.template.loaders.filesystem.Loader",
    "django.template.loaders.app_directories.Loader",
]
