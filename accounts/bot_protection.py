"""Optional Turnstile: mandatory for production signup, bypassed in local DEBUG only.

Proxy IP is intentionally not sent to the verification provider until TV4
sets up a trusted source address. Siteverify is always called server-side.
"""
import json
import logging
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings

logger = logging.getLogger("security.tv1")
SITEVERIFY = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


def verify_registration_challenge(request):
    secret = getattr(settings, "TV1_TURNSTILE_SECRET_KEY", "")
    site_key = getattr(settings, "TV1_TURNSTILE_SITE_KEY", "")
    if not secret or not site_key:
        # No silent bypass on the public deployment.
        return bool(settings.DEBUG) and not getattr(settings, "TV1_REQUIRE_TURNSTILE", False)

    token = request.POST.get("cf-turnstile-response", "")[:2049]
    if not token or len(token) > 2048:
        return False
    data = urlencode({"secret": secret, "response": token}).encode("ascii")
    outgoing = Request(SITEVERIFY, data=data, method="POST")
    try:
        with urlopen(outgoing, timeout=4) as response:
            result = json.loads(response.read(8192))
    except (URLError, OSError, ValueError, TimeoutError):
        logger.warning("turnstile_verification_unavailable")
        return False
    if result.get("success") is not True or result.get("action") != "tv1_register":
        return False
    expected = getattr(settings, "TV1_TURNSTILE_EXPECTED_HOSTNAME", "")
    if expected and result.get("hostname") != expected:
        return False
    return True
