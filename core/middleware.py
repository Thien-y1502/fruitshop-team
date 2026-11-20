from django.conf import settings
from django.http import HttpResponse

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