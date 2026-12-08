from django.urls import path

from . import checkout_views


app_name = "checkout"
urlpatterns = [
    path("", checkout_views.review, name="review"),
    path("place/", checkout_views.place, name="place"),
    path("receipt/<str:order_ref>/", checkout_views.receipt, name="receipt"),
]
