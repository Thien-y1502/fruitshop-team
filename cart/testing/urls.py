from django.urls import include, path


urlpatterns = [
    path("cart/", include("cart.urls")),
    path("", include("config.urls")),
]
