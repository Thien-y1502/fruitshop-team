import hmac
import time

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model, login
from django.contrib.auth.views import PasswordChangeView
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from dbsec.crypto import DecryptionError, decrypt_text, encrypt_text
from core.request_ip import client_ip

from .enrollment import token_digest, valid_grant
from .events import record_event
from .forms import AdminLoginForm, EnrollmentCodeForm, EnrollmentCredentialsForm
from .models import TOTPDevice
from .services import (PENDING_SESSION_KEY, consume_code, is_verified,
                       mark_verified, release_attempt, reserve_attempts, reserve_totp_attempt)
from .totp import generate_secret, matching_step, provisioning_uri

ERROR = "Không thể xác thực. Vui lòng kiểm tra thông tin hoặc thử lại sau."


class AdminPasswordChangeView(PasswordChangeView):
    def form_valid(self, form):
        from . import events
        from .services import MFA_SESSION_KEY

        response = super().form_valid(form)
        events.record_event(self.request.user, "admin_password_changed", "User", self.request.user.pk,
                            request=self.request)
        # A changed password/session must pass MFA again before entering admin.
        self.request.session.pop(MFA_SESSION_KEY, None)
        return response


def _error_form(form_type, message=ERROR):
    form = form_type({})
    form.is_valid()
    form.errors.clear()
    form.add_error(None, message)
    return form


def _staff(request, form):
    if not form.is_valid():
        return None
    request._admin_mfa_authentication = True
    try:
        user = authenticate(request, username=form.cleaned_data["username"], password=form.cleaned_data["password"])
    finally:
        request._admin_mfa_authentication = False
    return user if user and user.is_active and user.is_staff else None


def _attempt(request, username):
    return reserve_attempts(username[:150], client_ip(request))


def _context(site, request, **values):
    return {**site.each_context(request), "site": site, "enrollment_enabled": settings.TOTP_ENROLLMENT_ENABLED, **values}


@never_cache
@sensitive_post_parameters("password", "code")
@require_http_methods(["GET", "POST"])
def admin_login(request, site, extra_context=None):
    if request.method == "GET" and is_verified(request):
        return redirect(f"{site.name}:index")
    form = AdminLoginForm(request.POST if request.method == "POST" else None)
    if request.method == "POST":
        key = _attempt(request, request.POST.get("username", ""))
        user = _staff(request, form) if key else None
        device = TOTPDevice.objects.filter(user=user, is_active=True).first() if user else None
        totp_key = reserve_totp_attempt(user) if device else None
        if device and totp_key and consume_code(device, form.cleaned_data["code"]):
            login(request, user)
            request.session.pop(PENDING_SESSION_KEY, None)
            mark_verified(request, user, device)
            release_attempt(key)
            release_attempt(totp_key)
            record_event(user, "mfa_login_success", object_id=device.pk, request=request)
            # A submitted next URL must never take a staff session outside the admin.
            return redirect(f"{site.name}:index")
        blocked = not key or (device is not None and not totp_key)
        if device is not None and totp_key:
            # Password was right but the code was wrong: record which account (by id only).
            record_event(None, "mfa_code_failed", "User", user.pk, request=request)
        elif device is not None:
            record_event(None, "mfa_login_blocked", "User", user.pk, request=request)
        else:
            record_event(None, "mfa_login_blocked" if blocked else "mfa_login_failed",
                         request=request)
        form = _error_form(AdminLoginForm)  # identical errors for unknown, disabled, locked or malformed credentials
    return render(request, "mfa/login.html", _context(site, request, form=form, title="Đăng nhập quản trị"))


def _pending(request):
    pending = request.session.get(PENDING_SESSION_KEY)
    if not isinstance(pending, dict) or not 0 <= time.time() - pending.get("started", 0) < 600:
        request.session.pop(PENDING_SESSION_KEY, None)
        return None, None
    user = get_user_model().objects.filter(pk=pending.get("user_id"), is_active=True, is_staff=True).first()
    if (not user or not hmac.compare_digest(user.get_session_auth_hash(), pending.get("auth_hash", ""))
            or not valid_grant(user, pending.get("grant_digest", ""))):
        request.session.pop(PENDING_SESSION_KEY, None)
        return None, None
    return user, pending


@never_cache
@sensitive_post_parameters("password", "code", "enrollment_token")
@require_http_methods(["GET", "POST"])
def enroll(request, site):
    if not settings.TOTP_ENROLLMENT_ENABLED:
        request.session.pop(PENDING_SESSION_KEY, None)
        raise Http404
    user, pending = _pending(request)
    credentials_form = EnrollmentCredentialsForm()
    code_form = EnrollmentCodeForm()
    if request.method == "POST" and request.POST.get("stage") == "start":
        credentials_form = EnrollmentCredentialsForm(request.POST)
        key = _attempt(request, request.POST.get("username", ""))
        user = _staff(request, credentials_form) if key else None
        grant = valid_grant(user, token_digest(credentials_form.cleaned_data["enrollment_token"])) if user else None
        if grant and not TOTPDevice.objects.filter(user=user).exists():
            request.session.cycle_key()
            request.session[PENDING_SESSION_KEY] = {
                "user_id": user.pk, "auth_hash": user.get_session_auth_hash(),
                "secret": encrypt_text(generate_secret()), "started": time.time(), "backend": user.backend,
                "grant_digest": grant.token_digest,
            }
            release_attempt(key)
            # A successful password check must not reset earlier MFA failures.
            record_event(user, "mfa_enrollment_started", request=request)
            return redirect(f"{site.name}:mfa_enroll")
        user, pending = None, None
        request.session.pop(PENDING_SESSION_KEY, None)
        credentials_form = _error_form(EnrollmentCredentialsForm)
        record_event(None, "mfa_enrollment_failed" if key else "mfa_enrollment_blocked",
                     request=request)
    elif request.method == "POST":
        key = _attempt(request, user.get_username() if user else "")
        totp_key = reserve_totp_attempt(user) if key and user else None
        code_form = EnrollmentCodeForm(request.POST)
        step = None
        if totp_key and code_form.is_valid():
            try:
                step = matching_step(decrypt_text(pending["secret"]), code_form.cleaned_data["code"])
            except (DecryptionError, ValueError, TypeError):
                step = None
        if step is not None:
            try:
                with transaction.atomic():
                    # Serialize enrollment against any concurrent enrollment of this user.
                    locked_user = get_user_model().objects.select_for_update().get(pk=user.pk)
                    grant = valid_grant(locked_user, pending["grant_digest"])
                    if (not locked_user.is_active or not locked_user.is_staff
                            or not hmac.compare_digest(locked_user.get_session_auth_hash(), pending["auth_hash"])
                            or not grant):
                        raise IntegrityError("Enrollment credentials changed")
                    device = TOTPDevice.objects.create(user=locked_user, encrypted_secret=pending["secret"], last_step=step)
                    grant.delete()
            except IntegrityError:
                request.session.pop(PENDING_SESSION_KEY, None)
                record_event(user, "mfa_enrollment_failed", request=request)
                return redirect(f"{site.name}:login")
            # Enrollment consumes the code and creates a full MFA session.
            login(request, user, backend=pending["backend"])
            request.session.pop(PENDING_SESSION_KEY, None)
            mark_verified(request, user, device)
            release_attempt(key)
            release_attempt(totp_key)
            record_event(user, "mfa_enrollment_success", object_id=device.pk, request=request)
            return redirect(f"{site.name}:index")
        code_form = _error_form(EnrollmentCodeForm)
        if not user:
            credentials_form = _error_form(EnrollmentCredentialsForm, "Phiên đăng ký đã hết hạn. Vui lòng xác thực lại.")
        blocked = not key or (user is not None and not totp_key)
        record_event(user, "mfa_enrollment_blocked" if blocked else "mfa_enrollment_failed", request=request)
    secret = uri = None
    if pending:
        try:
            secret = decrypt_text(pending["secret"])
            uri = provisioning_uri(secret, user.get_username())
        except (DecryptionError, ValueError, TypeError):
            request.session.pop(PENDING_SESSION_KEY, None)
            return redirect(f"{site.name}:mfa_enroll")
    return render(request, "mfa/enroll.html", _context(
        site, request, title="Thiết lập xác thực hai bước", credentials_form=credentials_form,
        code_form=code_form, secret=secret, provisioning_uri=uri,
        login_url=reverse(f"{site.name}:login"),
    ))
