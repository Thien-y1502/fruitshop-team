from django.contrib import admin
from django.urls import path

from core import views

urlpatterns = [
    path("", views.home, name="home"),
    path("healthz", views.health, name="healthz"),
    path("admin/", admin.site.urls),
]
