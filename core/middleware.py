from django.conf import settings

from .security_headers import (
    CSP_POLICY,
    SECURITY_HEADERS,
)

from django.core.exceptions import (
    RequestDataTooBig,
    TooManyFieldsSent,
    TooManyFilesSent,
)

from django.http import HttpResponse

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
        admin_prefix = f"/{settings.ADMIN_URL}"

        content_type = response.get(
            "Content-Type", ""
        ).split(";")[0].strip().lower()

        is_admin = request.path.startswith(admin_prefix)
        is_html = content_type == "text/html"

        if is_html and not is_admin:
            response["Content-Security-Policy"] = CSP_POLICY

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

    def __call__(self, request):
        raw_length = request.META.get("CONTENT_LENGTH")

        if raw_length not in (None, ""):
            try:
                length = int(raw_length)
            except (ValueError, TypeError):
                return HttpResponse(
                    "Content-Length khong hop le",
                    status=400,
                )

            if length < 0:
                return HttpResponse(
                    "Content-Length khong hop le",
                    status=400,
                )

            if length > self.MAX_BODY_BYTES:
                return HttpResponse(
                    "Yeu cau vuot gioi han cho phep",
                    status=413,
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
            return HttpResponse(
                "Yeu cau vuot gioi han cho phep",
                status=413,
            )

        except TooManyFieldsSent:
            return HttpResponse(
                "Qua nhieu truong du lieu",
                status=400,
            )

        except TooManyFilesSent:
            return HttpResponse(
                "Khong ho tro tai tep len",
                status=415,
            )

        return self.get_response(request)