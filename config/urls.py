
from django.contrib import admin
from django.conf import settings
from django.urls import path, include
from core import views

urlpatterns = [
    path("", views.home, name="home"),
    path("healthz", views.health, name="healthz"),

    # TV1 - Customer authentication
    path("accounts/", include("accounts.urls")),

    # TV2 - Secure administration
    path(settings.ADMIN_URL, admin.site.urls),

    path("robots.txt", views.robots_txt, name="robots_txt"),

    path("cart/", include("cart.urls")),
    path("checkout/", include("orders.checkout_urls")),
    path("orders/", include("orders.urls")),
    path("san-pham/", include("catalog.urls")),
]
