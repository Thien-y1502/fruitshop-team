"""Customer endpoints. Admin/staff authentication stays with TV2 MFA."""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.tokens import default_token_generator
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.encoding import force_str
from django.utils.http import url_has_allowed_host_and_scheme, urlsafe_base64_decode
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

from audit.models import AuditEvent
from audit.services import record_event, aggregate_auth_signal
from .auth_flow import complete_primary_auth
from .bot_protection import verify_registration_challenge
from .forms import CustomerPasswordChangeForm, RegistrationForm
from .lockout import (is_rate_limited, register_failure, is_registration_limited,
                      register_registration_attempt, is_existing_login_identity)
from .registration import begin_registration, queue_resend
from .models import RegistrationReservation


GENERIC_SIGNUP_MESSAGE = (
    "Nếu thông tin hợp lệ, chúng tôi sẽ gửi hướng dẫn xác minh tới email của bạn."
)


def _safe_next(request):
    candidate = request.POST.get("next") or request.GET.get("next", "")
    if candidate and url_has_allowed_host_and_scheme(
        candidate, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return candidate
    return reverse("accounts:dashboard")


def _signup_response(request):
    # Same HTTP status/content for existing username, existing email, and new
    # account; verification emails are queued, never sent synchronously here.
    return render(request, "accounts/registration_submitted.html", {
        "notice": GENERIC_SIGNUP_MESSAGE,
    })


@never_cache
@csrf_protect
@sensitive_post_parameters("password1", "password2")
@require_http_methods(["GET", "POST"])
def register_view(request):
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")
    form = RegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        username = form.cleaned_data["username"]
        email = form.cleaned_data["email"]
        # Validate bot token BEFORE any counter/database writes; otherwise
        # bots could fill the registration counter table with random emails.
        if verify_registration_challenge(request) and not is_registration_limited(username, email):
            register_registration_attempt(username, email)
            begin_registration(username, email, form.cleaned_data["password1"])
        return _signup_response(request)
    return render(request, "accounts/register.html", {
        "form": form,
        "turnstile_site_key": getattr(settings, "TV1_TURNSTILE_SITE_KEY", ""),
    })


@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
def resend_verification_view(request):
    if request.method == "POST":
        # Both identifiers must be provided, but never report if they exist.
        username = request.POST.get("username", "")[:150]
        email = request.POST.get("email", "")[:254].strip().casefold()
        if (username and email and verify_registration_challenge(request)
                and not is_registration_limited(username, email)):
            register_registration_attempt(username, email)
            queue_resend(username, email)
        return _signup_response(request)
    return render(request, "accounts/resend_verification.html", {
        "turnstile_site_key": getattr(settings, "TV1_TURNSTILE_SITE_KEY", ""),
    })


@never_cache
@csrf_protect
@require_http_methods(["GET", "POST"])
def activate_view(request, uidb64, token):
    try:
        uid = force_str(urlsafe_base64_decode(uidb64))
        user = get_user_model().objects.get(pk=uid)
    except (TypeError, ValueError, OverflowError, UnicodeDecodeError,
            get_user_model().DoesNotExist):
        user = None
    if (user is None or user.is_active or user.is_staff or user.is_superuser
            or not RegistrationReservation.objects.filter(user=user).exists()
            or not default_token_generator.check_token(user, token)):
        return render(request, "accounts/activation_invalid.html", status=400)
    # GET only displays a confirmation form. Mail scanners prefetch links;
    # they must never activate accounts merely by fetching a URL.
    if request.method == "GET":
        return render(request, "accounts/activation_confirm.html")
    # No automatic login. User must POST with CSRF to finish activation.
    with transaction.atomic():
        updated = get_user_model().objects.filter(pk=user.pk, is_active=False).update(is_active=True)
        if updated:
            record_event(request, AuditEvent.Event.REGISTER, actor=user)
    messages.success(request, "Tài khoản đã được xác minh. Bạn có thể đăng nhập.")
    return redirect("accounts:login")


@never_cache
@csrf_protect
@sensitive_post_parameters("password")
@require_http_methods(["GET", "POST"])
def login_view(request):
    if request.user.is_authenticated:
        return redirect("accounts:dashboard")
    next_url = _safe_next(request)
    form = AuthenticationForm(request, data=request.POST or None)
    if request.method == "POST":
        username = request.POST.get("username", "")[:150]
        if is_rate_limited(request, username):
            form = AuthenticationForm(request, initial={"username": username})
            aggregate_auth_signal("login_blocked")
            messages.error(request, "Thông tin đăng nhập không hợp lệ hoặc cần thử lại sau.")
            # Same public HTTP status/body structure as other invalid logins
            # so a lock does not become an account-enumeration oracle.
            return render(request, "accounts/login.html", {
                "form": form, "next": next_url,
            })
        if form.is_valid():
            return complete_primary_auth(request, form.get_user(), username, next_url)
        if is_existing_login_identity(username):
            register_failure(request, username)
            record_event(request, AuditEvent.Event.LOGIN_FAILED, username=username)
        else:
            # One bounded aggregate counter per minute, rather than unbounded
            # AuditEvent/LoginThrottle rows for arbitrary forged usernames.
            aggregate_auth_signal("unknown_login_failure")
        # Discard bound form errors (which could reveal a different response
        # structure than the rate-limited path). Authentication was already
        # evaluated above, so no second authentication occurs.
        form = AuthenticationForm(request, initial={"username": username})
        messages.error(request, "Thông tin đăng nhập không hợp lệ hoặc cần thử lại sau.")
    return render(request, "accounts/login.html", {"form": form, "next": next_url})


@csrf_protect
@require_POST
def logout_view(request):
    if request.user.is_authenticated:
        record_event(request, AuditEvent.Event.LOGOUT, actor=request.user)
    logout(request)
    messages.success(request, "Bạn đã đăng xuất.")
    return redirect("accounts:login")


@login_required
@never_cache
def dashboard_view(request):
    recent_events = request.user.security_audit_events.all()[:10]
    return render(request, "accounts/dashboard.html", {"recent_events": recent_events})


@login_required
@never_cache
@csrf_protect
@sensitive_post_parameters("old_password", "new_password1", "new_password2")
@require_http_methods(["GET", "POST"])
def password_change_view(request):
    form = CustomerPasswordChangeForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        update_session_auth_hash(request, user)
        record_event(request, AuditEvent.Event.PASSWORD_CHANGED, actor=user)
        messages.success(request, "Đổi mật khẩu thành công.")
        return redirect("accounts:dashboard")
    return render(request, "accounts/password_change.html", {"form": form})
