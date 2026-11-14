import copy

from config.settings.dev import *  # noqa: F403


INSTALLED_APPS = list(INSTALLED_APPS)  # noqa: F405
for _label in ("catalog", "cart", "orders"):
    if not any(app == _label or app.startswith(_label + ".") for app in INSTALLED_APPS):
        INSTALLED_APPS.append(f"{_label}.apps.{_label.title()}Config")
DATABASES = {"default": {
    "ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:", "TEST": {"NAME": ":memory:"},
}}
ROOT_URLCONF = "orders.testing.urls"
LOGIN_URL = "/accounts/login/"  # Redirect contract only, no fake Accounts app.
TEST_RUNNER = "orders.testing.runner.CheckoutTestRunner"
DEBUG = False

LOGGING = copy.deepcopy(LOGGING)  # noqa: F405
LOGGING["loggers"]["security.orders"] = {
    "handlers": ["security_console"], "level": "INFO", "propagate": False,
}

# Test fixtures, not production templates. TV4 owns the real HTML/CSS.
TEMPLATES = copy.deepcopy(TEMPLATES)  # noqa: F405
TEMPLATES[0]["APP_DIRS"] = False
TEMPLATES[0]["OPTIONS"]["loaders"] = [
    ("django.template.loaders.locmem.Loader", {
        "orders/checkout_review.html": """<!doctype html><html lang="vi"><body>
        <form method="post" action="{% url 'checkout:place' %}">{% csrf_token %}{{ form.as_p }}</form>
        {% if error %}<p>{{ error }}</p>{% endif %}
        {% for line in snapshot.items %}<p>{{ line.name }} {{ line.quantity }} {{ line.unit_price }}</p>{% endfor %}
        <p>{{ snapshot.total }}</p></body></html>""",
        "orders/checkout_receipt.html": """<!doctype html><html lang="vi"><body>
        <h1>Đơn hàng {{ receipt.order_id }}</h1><p>{{ receipt.status_label }} {{ receipt.created_at }}</p>
        {% for line in receipt.items %}<p>{{ line.product_name }} {{ line.product_slug }}
        {{ line.quantity }} {{ line.unit_price }} {{ line.line_total }}</p>{% endfor %}
        <p>{{ receipt.total }}</p></body></html>""",
        "cart/detail.html": """<form method="post">{% csrf_token %}{{ form.as_p }}</form>
        {% for line in snapshot.items %}{{ line.name }} {{ line.quantity }}{% endfor %}""",
    }),
    "django.template.loaders.filesystem.Loader",
    "django.template.loaders.app_directories.Loader",
]
