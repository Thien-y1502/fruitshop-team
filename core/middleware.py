import hmac
from ipaddress import ip_address, ip_network

from django.conf import settings
from django.http import HttpResponse

from config.settings.admin_security import is_valid_hostname

from .security_headers import (
    CSP_POLICY,
    CSP_NON_HTML_POLICY,
    SECURITY_HEADERS,
)

from django.core.exceptions import (
    RequestDataTooBig,
    TooManyFieldsSent,
    TooManyFilesSent,
)

from django.shortcuts import render

class EdgeProxyMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    @staticmethod
    def _reject():
        response = HttpResponse(
            "Not Found",
            status=404,
            content_type="text/plain; charset=utf-8",
        )
        for name, value in SECURITY_HEADERS.items():
            response[name] = value
        response["Content-Security-Policy"] = CSP_NON_HTML_POLICY
        response["Cache-Control"] = "no-store"
        return response

    def __call__(self, request):
        edge_secret = getattr(settings, "EDGE_PROXY_SECRET", "")
        if not edge_secret:
            return self.get_response(request)

        if request.path_info == "/healthz" and request.method in ("GET", "HEAD"):
            return self.get_response(request)

        trusted_cidrs = getattr(settings, "TRUSTED_PROXY_CIDRS", ())
        if not trusted_cidrs:
            return self._reject()

        try:
            peer = ip_address(request.META.get("REMOTE_ADDR", ""))
            networks = [ip_network(cidr) for cidr in trusted_cidrs]
        except (ValueError, TypeError):
            return self._reject()

        if not any(peer in network for network in networks):
            return self._reject()

        provided_secret = request.META.get("HTTP_X_EDGE_PROXY_SECRET", "")
        if not isinstance(provided_secret, str) or not hmac.compare_digest(
            provided_secret.encode("utf-8"),
            edge_secret.encode("utf-8"),
        ):
            return self._reject()

        raw_edge_host = request.META.get("HTTP_X_EDGE_HOST", "")
        if not isinstance(raw_edge_host, str):
            return self._reject()
        edge_host = raw_edge_host.strip().lower()
        if not is_valid_hostname(edge_host):
            return self._reject()

        request.META["HTTP_HOST"] = edge_host
        request._verified_edge_proxy = True
        return self.get_response(request)


class SubdomainIsolationMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        admin_hosts = getattr(settings, "ADMIN_HOSTS", ())
        if not admin_hosts:
            return self.get_response(request)

        host = request.get_host().split(":", 1)[0].lower()
        path_info = request.path_info
        admin_prefix = f"/{settings.ADMIN_URL}"
        admin_bare = admin_prefix.rstrip("/")

        if host not in admin_hosts:
            if path_info in ("/admin", admin_bare) or path_info.startswith(("/admin/", admin_prefix)):
                return render(request, "404.html", status=404)
            return self.get_response(request)

        allowed = (
            path_info == admin_bare
            or path_info.startswith(admin_prefix)
            or path_info.startswith(settings.STATIC_URL)
            or path_info in ("/robots.txt", "/healthz")
        )
        if not allowed:
            return render(request, "404.html", status=404)
        return self.get_response(request)


class SecurityHeadersMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        # Apply shared security headers.
        for name, value in SECURITY_HEADERS.items():
            response.setdefault(name, value)

        # Keep Django Admin in CSP Report-Only mode
        # until all admin and MFA workflows are verified.
        content_type = response.get(
            "Content-Type", ""
        ).split(";")[0].strip().lower()

        is_html = content_type == "text/html"

        response["Content-Security-Policy"] = (
            CSP_POLICY if is_html else CSP_NON_HTML_POLICY
        )
        if "Content-Security-Policy-Report-Only" in response:
            del response[
                "Content-Security-Policy-Report-Only"
            ]

        # Prevent caching of dynamic responses.
        response["Cache-Control"] = "no-store"

        return response

class RequestLimitsMiddleware:
    MAX_BODY_BYTES = 256 * 1024

    def __init__(self, get_response):
        self.get_response = get_response

    @staticmethod
    def _error_response(request, status, title, description):
        return render(
            request,
            "request_limit_error.html",
            {
                "error_code": status,
                "title": title,
                "description": description,
            },
            status=status,
        )

    def __call__(self, request):
        raw_length = request.META.get("CONTENT_LENGTH")

        if raw_length not in (None, ""):
            try:
                length = int(raw_length)
            except (ValueError, TypeError):
                return self._error_response(
                    request,
                    400,
                    "Yêu cầu không hợp lệ",
                    "Content-Length không hợp lệ.",
                )

            if length < 0:
                return self._error_response(
                    request,
                    400,
                    "Yêu cầu không hợp lệ",
                    "Content-Length không hợp lệ.",
                )

            if length > self.MAX_BODY_BYTES:
                return self._error_response(
                    request,
                    413,
                    "Dữ liệu gửi lên quá lớn",
                    "Yêu cầu vượt giới hạn cho phép.",
                )

        try:
            # Enforce the GET parameter count limit.
            _ = request.GET

            if request.method in ("POST", "PUT", "PATCH"):
                # Trigger the request body size validation.
                _ = request.body

            if request.method == "POST":
                # Parse form data, including multipart forms.
                # Django checks field and file count limits.
                _ = request.POST

        except RequestDataTooBig:
            return self._error_response(
                request,
                413,
                "Dữ liệu gửi lên quá lớn",
                "Yêu cầu vượt giới hạn cho phép.",
            )

        except TooManyFieldsSent:
            return self._error_response(
                request,
                400,
                "Yêu cầu không hợp lệ",
                "Yêu cầu chứa quá nhiều trường dữ liệu.",
            )

        except TooManyFilesSent:
            return self._error_response(
                request,
                415,
                "Không hỗ trợ tải tệp",
                "Hệ thống không hỗ trợ tải tệp lên.",
            )

        return self.get_response(request)