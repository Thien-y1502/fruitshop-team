
"""TV1 security audit trail."""

from django.conf import settings
from django.db import models


class AuditEvent(models.Model):

    class Event(models.TextChoices):
        REGISTER = "register", "Account registered"
        LOGIN_SUCCESS = "login_success", "Successful login"
        LOGIN_FAILED = "login_failed", "Failed login"
        LOGIN_BLOCKED = "login_blocked", "Rate-limit rejection"
        LOGOUT = "logout", "Logout"
        PASSWORD_CHANGED = "password_changed", "Password changed"

    event = models.CharField(
        max_length=64,
        choices=Event.choices,
    )

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="security_audit_events",
    )

    username = models.CharField(max_length=150, blank=True)

    ip_address = models.GenericIPAddressField(
        null=True,
        blank=True,
    )

    user_agent = models.CharField(
        max_length=512,
        blank=True,
    )

    # TV2 MFA/Admin integration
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
        return (
            f"{self.created_at} | "
            f"{self.event} | {self.username}"
        )
