from django.apps import AppConfig


class MFAConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "mfa"
    verbose_name = "Xác thực hai bước"
