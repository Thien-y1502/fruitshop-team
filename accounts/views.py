from django.contrib import messages
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_POST

from audit.models import AuditEvent
from audit.services import record_event
from .auth_flow import complete_primary_auth
from .forms import DUPLICATE_USERNAME, RegistrationForm
from .lockout import release, reserve_login_attempt, reserve_registration

# One message for wrong username, wrong password, staff account and lockout (SR-07).
INVALID_LOGIN = 'Thông tin đăng nhập không hợp lệ.'
REGISTER_LIMITED = 'Bạn đã thử đăng ký quá nhiều lần. Vui lòng thử lại sau.'


def _safe_next(request):
    candidate = request.POST.get('next') or request.GET.get('next', '')
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return reverse('accounts:dashboard')


@never_cache
@csrf_protect
@sensitive_post_parameters('password1', 'password2')
@require_http_methods(['GET', 'POST'])
def register_view(request):
    if request.user.is_authenticated:
        return redirect('accounts:dashboard')
    if request.method != 'POST':
        return render(request, 'accounts/register.html', {'form': RegistrationForm()})

    if reserve_registration(request) is None:
        record_event(request, AuditEvent.Event.REGISTER_BLOCKED)
        form = RegistrationForm(initial={'username': request.POST.get('username', '')[:150]})
        return render(request, 'accounts/register.html', {'form': form, 'limit_error': REGISTER_LIMITED},
                      status=429)

    form = RegistrationForm(request.POST)
    if form.is_valid():
        try:
            with transaction.atomic():
                user = form.save()
                record_event(request, AuditEvent.Event.REGISTER, actor=user)
        except IntegrityError:
            # A concurrent request registered the same name (case-insensitive index on MySQL).
            form.add_error('username', DUPLICATE_USERNAME)
        else:
            messages.success(request, 'Đăng ký thành công! Bạn có thể đăng nhập.')
            return redirect('accounts:login')
    return render(request, 'accounts/register.html', {'form': form})


@sensitive_variables('password')
def _failed_login(request, username, next_url, event, password=None):
    if password is not None:
        # Spend the same hashing time as a real check so a lockout is not visible by timing.
        get_user_model()().set_password(password)
    record_event(request, event, username=username)
    messages.error(request, INVALID_LOGIN)
    form = AuthenticationForm(request, initial={'username': username})
    return render(request, 'accounts/login.html', {'form': form, 'next': next_url})


@never_cache
@csrf_protect
@sensitive_post_parameters('password')
@sensitive_variables('password')
@require_http_methods(['GET', 'POST'])
def login_view(request):
    if request.user.is_authenticated:
        return redirect('accounts:dashboard')
    next_url = _safe_next(request)
    if request.method != 'POST':
        form = AuthenticationForm(request)
        return render(request, 'accounts/login.html', {'form': form, 'next': next_url})

    username = request.POST.get('username', '')[:150]
    password = request.POST.get('password', '')[:4096]
    # Reserve before authenticate(): over a limit even the right password is refused (SR-05).
    reservation = reserve_login_attempt(request, username)
    if reservation is None:
        return _failed_login(request, username, next_url, AuditEvent.Event.LOGIN_BLOCKED, password=password)

    form = AuthenticationForm(request, data=request.POST)
    if form.is_valid():
        response = complete_primary_auth(request, form.get_user(), next_url)
        if response is not None:
            release(reservation)
            return response
        return _failed_login(request, username, next_url, AuditEvent.Event.LOGIN_FAILED)
    if set(form.errors) - {'__all__'}:
        # Empty fields: nothing about the account is revealed, keep the field errors.
        return render(request, 'accounts/login.html', {'form': form, 'next': next_url})
    return _failed_login(request, username, next_url, AuditEvent.Event.LOGIN_FAILED)


@csrf_protect
@require_POST
def logout_view(request):
    if request.user.is_authenticated:
        record_event(request, AuditEvent.Event.LOGOUT, actor=request.user)
    logout(request)
    messages.success(request, 'Bạn đã đăng xuất.')
    return redirect('accounts:login')


@login_required
@never_cache
def dashboard_view(request):
    recent_events = request.user.security_audit_events.all()[:10]
    return render(request, 'accounts/dashboard.html', {'recent_events': recent_events})


@login_required
@never_cache
@csrf_protect
@sensitive_post_parameters('old_password', 'new_password1', 'new_password2')
@require_http_methods(['GET', 'POST'])
def password_change_view(request):
    form = PasswordChangeForm(request.user, request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        # Keeps this session; every other session of the user is logged out (FR-03).
        update_session_auth_hash(request, user)
        record_event(request, AuditEvent.Event.PASSWORD_CHANGED, actor=user)
        messages.success(request, 'Đổi mật khẩu thành công.')
        return redirect('accounts:dashboard')
    return render(request, 'accounts/password_change.html', {'form': form})
