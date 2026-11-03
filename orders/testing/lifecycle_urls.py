from django.conf import settings
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("", include("orders.testing.urls")),
    path("orders/", include("orders.urls")),
    path(settings.ADMIN_URL, admin.site.urls),
]
