"""Template context shared by every page (TV4)."""
import os
import re

_VERSION = re.compile(r"\A[0-9A-Za-z._-]{1,40}\Z")


def app_version(request):
    """Deployed commit, shown in the footer so the deploy smoke test can check it (DL-05)."""
    value = os.environ.get("APP_VERSION", "dev")
    return {"app_version": value if _VERSION.match(value) else "dev"}
