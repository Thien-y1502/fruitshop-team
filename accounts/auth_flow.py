"""TV2 MFA integration point: replace this password-only completion flow.

IMPORTANT: Once MFA is enabled, verified passwords must initiate an MFA
challenge instead of calling login(). Record LOGIN_SUCCESS only after the
second factor has passed. Do not simply add MFA views while leaving this
function as-is, or the main sign-in will bypass MFA.
"""
from django.contrib.auth import login
from django.shortcuts import redirect

from audit.models import AuditEvent
from audit.services import record_event
from .lockout import clear_identity_failures
from django.core.exceptions import PermissionDenied


def complete_primary_auth(request, user, username, next_url):
    """Complete customer login without bypassing staff MFA."""

    # Block staff/admin accounts from customer login
    if user.is_staff or user.is_superuser:
        raise PermissionDenied(
            "Staff accounts must authenticate through MFA."
        )

    # Customer authentication
    login(request, user)

    # Clear failed login attempts
    clear_identity_failures(request, username)

    # Record successful login
    record_event(
        request,
        AuditEvent.Event.LOGIN_SUCCESS,
        actor=user
    )

    return redirect(next_url)
