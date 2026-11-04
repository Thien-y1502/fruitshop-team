from django.urls import path
from . import views

app_name = "accounts"
urlpatterns = [
    path("", views.dashboard_view, name="dashboard"),
    path("register/", views.register_view, name="register"),
    path("register/resend/", views.resend_verification_view, name="resend_verification"),
    path("activate/<uidb64>/<token>/", views.activate_view, name="activate"),
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("password-change/", views.password_change_view, name="password_change"),
]
