"""Column encryption for sensitive values (DR-10). Fernet = AES-128-CBC + HMAC-SHA256."""
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


class DecryptionError(ValueError):
    pass


def _fernet():
    return Fernet(settings.FIELD_ENCRYPTION_KEY.encode("ascii"))


def encrypt_text(value: str) -> str:
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_text(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeError) as exc:
        # wrong key or modified value; callers must treat this as a failed check
        raise DecryptionError("encrypted value cannot be verified") from exc
