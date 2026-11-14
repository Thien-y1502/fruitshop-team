from django.urls import include, path


# Deliberately no admin mount: transition_order is not implemented in this phase.
urlpatterns = [
    path("checkout/", include("orders.checkout_urls")),
    path("cart/", include("cart.urls")),
]
