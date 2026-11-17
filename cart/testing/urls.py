from django.urls import include, path
from config.urls import urlpatterns as shared_patterns


urlpatterns = list(shared_patterns)
if not any(getattr(route, "namespace", None) == "cart" for route in urlpatterns):
    urlpatterns.append(path("cart/", include("cart.urls")))
