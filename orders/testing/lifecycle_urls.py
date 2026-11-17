from django.urls import include, path
from .urls import urlpatterns as checkout_patterns

urlpatterns = list(checkout_patterns)
if not any(getattr(route, "namespace", None) == "orders" for route in urlpatterns):
    urlpatterns.append(path("orders/", include("orders.urls")))
