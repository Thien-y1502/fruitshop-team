from django.contrib import messages
from django.contrib.auth import logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

from audit.models import AuditEvent
from audit.services import record_event
from .auth_flow import complete_primary_auth
from .forms import RegistrationForm
from .lockout import is_rate_limited, register_failure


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
    form = RegistrationForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        record_event(request, AuditEvent.Event.REGISTER, actor=user)
        messages.success(request, 'Đăng ký thành công! Bạn có thể đăng nhập.')
        return redirect('accounts:login')
    return render(request, 'accounts/register.html', {'form': form})


@never_cache
@csrf_protect
@sensitive_post_parameters('password')
@require_http_methods(['GET', 'POST'])
def login_view(request):
    if request.user.is_authenticated:
        return redirect('accounts:dashboard')
    next_url = _safe_next(request)
    form = AuthenticationForm(request, data=request.POST or None)
    if request.method == 'POST':
        username = request.POST.get('username', '')[:150]
        if is_rate_limited(request, username):
            # Do not render the bound AuthenticationForm: accessing its errors
            # could otherwise trigger authentication while already locked out.
            form = AuthenticationForm(request, initial={'username': username})
            record_event(request, AuditEvent.Event.LOGIN_BLOCKED, username=username)
            messages.error(request, 'Quá nhiều lần thử. Vui lòng thử lại sau ít phút.')
            return render(
                request, 'accounts/login.html',
                {'form': form, 'next': next_url}, status=429,
            )
        if form.is_valid():
            return complete_primary_auth(request, form.get_user(), username, next_url)
        register_failure(request, username)
        record_event(request, AuditEvent.Event.LOGIN_FAILED, username=username)
        messages.error(request, 'Thông tin đăng nhập không hợp lệ.')
    return render(request, 'accounts/login.html', {'form': form, 'next': next_url})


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
        update_session_auth_hash(request, user)
        record_event(request, AuditEvent.Event.PASSWORD_CHANGED, actor=user)
        messages.success(request, 'Đổi mật khẩu thành công.')
        return redirect('accounts:dashboard')
    return render(request, 'accounts/password_change.html', {'form': form})
