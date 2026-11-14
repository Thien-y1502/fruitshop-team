from django.urls import path

from . import views

app_name = "orders"
urlpatterns = [
    path("", views.index, name="list"),
    path("<str:order_id>/", views.detail, name="detail"),
    path("<str:order_id>/cancel/", views.cancel, name="cancel"),
]
