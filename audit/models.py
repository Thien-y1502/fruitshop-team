"""Append-only security audit trail (SR-19).

No username is stored. Events of a known account keep only ``actor`` (its id).
Anonymous events (failed or blocked logins) keep ``subject_hmac``, a keyed hash
of the submitted name, so repeated attempts on one name can be correlated
without writing what was typed (it may be a password typed in the wrong box).
"""

from django.conf import settings
from django.db import models


class AuditEvent(models.Model):

    class Event(models.TextChoices):
        # TV1: customer accounts
        REGISTER = "register", "Đăng ký tài khoản"
        REGISTER_BLOCKED = "register_blocked", "Đăng ký bị chặn do vượt giới hạn"
        LOGIN_SUCCESS = "login_success", "Đăng nhập thành công"
        LOGIN_FAILED = "login_failed", "Đăng nhập thất bại"
        LOGIN_BLOCKED = "login_blocked", "Đăng nhập bị chặn do vượt giới hạn"
        LOGOUT = "logout", "Đăng xuất"
        PASSWORD_CHANGED = "password_changed", "Đổi mật khẩu"
        # TV2: admin and MFA
        MFA_LOGIN_SUCCESS = "mfa_login_success", "Quản trị: đăng nhập MFA thành công"
        MFA_LOGIN_FAILED = "mfa_login_failed", "Quản trị: đăng nhập MFA thất bại"
        MFA_CODE_FAILED = "mfa_code_failed", "Quản trị: sai mã TOTP"
        MFA_LOGIN_BLOCKED = "mfa_login_blocked", "Quản trị: đăng nhập bị chặn do vượt giới hạn"
        MFA_LOGOUT = "mfa_logout", "Quản trị: đăng xuất"
        MFA_ENROLLMENT_AUTHORIZED = "mfa_enrollment_authorized", "Quản trị: cấp quyền đăng ký TOTP"
        MFA_ENROLLMENT_STARTED = "mfa_enrollment_started", "Quản trị: bắt đầu đăng ký TOTP"
        MFA_ENROLLMENT_SUCCESS = "mfa_enrollment_success", "Quản trị: đăng ký TOTP thành công"
        MFA_ENROLLMENT_FAILED = "mfa_enrollment_failed", "Quản trị: đăng ký TOTP thất bại"
        MFA_ENROLLMENT_BLOCKED = "mfa_enrollment_blocked", "Quản trị: đăng ký TOTP bị chặn"
        MFA_DEVICE_REVOKED = "mfa_device_revoked", "Quản trị: thu hồi thiết bị TOTP"
        ADMIN_ROLE_ASSIGNED = "admin_role_assigned", "Quản trị: gán vai trò nhân viên"
        ADMIN_USER_ADDED = "admin_user_added", "Quản trị: thêm người dùng"
        ADMIN_USER_CHANGED = "admin_user_changed", "Quản trị: sửa người dùng"
        ADMIN_PASSWORD_CHANGED = "admin_password_changed", "Quản trị: đổi mật khẩu"
        # TV3: orders
        ORDER_PLACED = "order_placed", "Đặt đơn hàng"
        ORDER_CONFIRMED = "order_confirmed", "Xác nhận đơn hàng"
        ORDER_SHIPPED = "order_shipped", "Giao đơn hàng"
        ORDER_COMPLETED = "order_completed", "Hoàn tất đơn hàng"
        ORDER_CANCELLED = "order_cancelled", "Hủy đơn hàng"

    event = models.CharField(
        max_length=64,
        choices=Event.choices,
    )

    # PROTECT (DR-11): an account with audit history cannot be deleted.
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="security_audit_events",
    )

    subject_hmac = models.CharField(max_length=64, blank=True)

    ip_address = models.GenericIPAddressField(
        null=True,
        blank=True,
    )

    user_agent = models.CharField(
        max_length=512,
        blank=True,
    )

    object_type = models.CharField(
        max_length=64,
        blank=True,
    )

    object_id = models.CharField(
        max_length=64,
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["-created_at"],
                name="tv1_audit_created_idx",
            ),
            models.Index(
                fields=["event", "-created_at"],
                name="tv1_audit_event_idx",
            ),
        ]

    def __str__(self):
        return f"{self.created_at} | {self.event} | actor={self.actor_id or '-'}"
