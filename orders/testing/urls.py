from django.urls import include, path
from config.urls import urlpatterns as shared_patterns


# Keep real home/error/auth/Admin routes. Avoid duplicate namespaces once TV4
# installs the commerce routes in config.urls.
urlpatterns = list(shared_patterns)
for prefix, module, namespace in (
    ("checkout/", "orders.checkout_urls", "checkout"),
    ("cart/", "cart.urls", "cart"),
):
    if not any(getattr(route, "namespace", None) == namespace for route in urlpatterns):
        urlpatterns.append(path(prefix, include(module)))
