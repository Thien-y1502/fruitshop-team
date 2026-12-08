from django.urls import path

from . import views

app_name = "orders"
urlpatterns = [
    path("", views.index, name="list"),
    path("<str:order_ref>/", views.detail, name="detail"),
    path("<str:order_ref>/cancel/", views.cancel, name="cancel"),
]
