"""Finish a customer login after the password has been verified.

Staff and superusers never get a session from the customer form: they must use
the admin MFA login (SR-12). The authentication backend already refuses them;
this is the second line of defence, and it fails the same way as a wrong
password so the response does not reveal that an account is staff (SR-07).
"""
from django.contrib.auth import login
from django.shortcuts import redirect

from audit.models import AuditEvent
from audit.services import record_event


def complete_primary_auth(request, user, next_url):
    """Log the customer in, or return None when the account may not use this form."""
    if user.is_staff or user.is_superuser:
        return None
    # login() rotates the session key, which prevents session fixation (SR-15).
    login(request, user)
    record_event(request, AuditEvent.Event.LOGIN_SUCCESS, actor=user)
    return redirect(next_url)
