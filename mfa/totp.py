"""RFC 4226/6238; authentication uses SHA-1, six digits and 30-second steps."""
import base64
import hashlib
import hmac
import re
import secrets
import struct
import time
from urllib.parse import quote, urlencode


def generate_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def hotp(secret, counter, *, digits=6, algorithm="sha1"):
    if digits not in (6, 8) or algorithm not in ("sha1", "sha256", "sha512"):
        raise ValueError("Unsupported TOTP parameters")
    key = base64.b32decode(secret.upper() + "=" * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack(">Q", counter), getattr(hashlib, algorithm)).digest()
    offset = digest[-1] & 15
    value = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(value % (10 ** digits)).zfill(digits)


def totp(secret, timestamp=None, *, digits=6, algorithm="sha1"):
    timestamp = time.time() if timestamp is None else timestamp
    return hotp(secret, int(timestamp // 30), digits=digits, algorithm=algorithm)


def matching_step(secret, code, *, timestamp=None, last_step=-1):
    if not isinstance(code, str) or not re.fullmatch(r"[0-9]{6}", code):
        return None
    current = int((time.time() if timestamp is None else timestamp) // 30)
    matches = []
    # Compare all three candidates, including an already used step.
    for step in (current - 1, current, current + 1):
        if step >= 0 and hmac.compare_digest(hotp(secret, step), code) and step > last_step:
            matches.append(step)
    return max(matches) if matches else None


def provisioning_uri(secret, username, issuer="Secure Fruit Shop"):
    label = quote(f"{issuer}:{username}", safe="")
    query = urlencode({"secret": secret, "issuer": issuer, "algorithm": "SHA1", "digits": 6, "period": 30})
    return f"otpauth://totp/{label}?{query}"
