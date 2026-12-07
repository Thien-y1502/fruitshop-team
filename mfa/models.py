from django.conf import settings
from django.db import models


class TOTPDevice(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="totp_device")
    encrypted_secret = models.TextField("Khóa đã mã hóa")
    last_step = models.BigIntegerField("Bước đã sử dụng", default=-1)
    is_active = models.BooleanField("Đang hoạt động", default=True)
    created_at = models.DateTimeField("Ngày tạo", auto_now_add=True)

    class Meta:
        verbose_name = "Thiết bị TOTP"
        verbose_name_plural = "Thiết bị TOTP"
        constraints = [models.CheckConstraint(condition=models.Q(last_step__gte=-1), name="mfa_step_gte_minus_one")]

    def __str__(self):
        return f"Thiết bị #{self.pk}"


class AuthenticationAttempt(models.Model):
    key = models.CharField(max_length=64, unique=True)
    attempts = models.PositiveIntegerField(default=0)
    window_started = models.DateTimeField(db_index=True)

    class Meta:
        verbose_name = "Bộ đếm xác thực"
        verbose_name_plural = "Bộ đếm xác thực"


class TOTPEnrollmentGrant(models.Model):
    """An operator-issued, expiring, single-use permission to enroll a device."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    token_digest = models.CharField(max_length=64)
    auth_hash = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
