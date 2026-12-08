"""Isolated lifecycle integration fixtures; Checkout settings remain unchanged."""
import copy

from .settings import *  # noqa: F403

ROOT_URLCONF = "orders.testing.lifecycle_urls"
TEST_RUNNER = "orders.testing.lifecycle_runner.OrdersTestRunner"
TEMPLATES = copy.deepcopy(TEMPLATES)  # noqa: F405
TEMPLATES[0]["OPTIONS"]["loaders"].insert(0, ("django.template.loaders.locmem.Loader", {
    "orders/list.html": """{% for order in page %}<p>{{ order.public_code }} {{ order.status_label }}
    {{ order.created_at }} {{ order.total }}</p>{% endfor %}<p>{{ page.number }}</p>""",
    "orders/detail.html": """<h1>{{ receipt.public_code }}</h1>{{ receipt.status_label }}
    {% for line in receipt.items %}<p>{{ line.product_name }} {{ line.product_slug }}
    {{ line.quantity }} {{ line.unit_price }} {{ line.line_total }}</p>{% endfor %}{{ receipt.total }}
    {% if can_cancel %}<form method="post" action="{% url 'orders:cancel' receipt.public_id %}">
    {% csrf_token %}<button>Hủy đơn</button></form>{% endif %}""",
    "orders/error.html": "<p>{{ error }}</p>",
}))
