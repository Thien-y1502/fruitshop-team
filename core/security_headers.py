
# TV4 - SR-16: Shared HTTP security headers

CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "form-action 'self'; "
    "base-uri 'self'; "
    "object-src 'none'; "
    "frame-ancestors 'none'"
)

SECURITY_HEADERS = {
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Embedder-Policy": "require-corp",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": (
        "camera=(), microphone=(), geolocation=(), "
        "payment=(), usb=()"
    ),
    "X-Robots-Tag": "noindex",
    "Content-Security-Policy-Report-Only": CSP_POLICY,
}


def add_static_security_headers(headers, path, url):
    """Apply security headers to WhiteNoise static responses."""
    for name, value in SECURITY_HEADERS.items():
        headers[name] = value
