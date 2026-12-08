"""RFC 6238 TOTP (SHA-1, 6 digits, 30 s) and at-rest encryption of the shared secret.

Implemented directly (a few lines of hmac) rather than adding a dependency; verified against the RFC test vectors.
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings

PERIOD = 30
DIGITS = 6
WINDOW = 1  # accept the previous and next step to tolerate clock drift


def generate_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _hotp(secret: str, counter: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % 10**DIGITS
    return str(code).zfill(DIGITS)


def current_step(now: float | None = None) -> int:
    return int((time.time() if now is None else now) // PERIOD)


def totp(secret: str, step: int) -> str:
    return _hotp(secret, step)


def match_step(secret: str, code: str, now: float | None = None) -> int | None:
    """The time step the code is valid for (within the drift window), or None."""
    code = code.strip().replace(" ", "")
    if len(code) != DIGITS or not code.isdigit():
        return None
    base = current_step(now)
    found: int | None = None
    for step in range(base - WINDOW, base + WINDOW + 1):  # no early exit: constant work per attempt
        if hmac.compare_digest(_hotp(secret, step), code):
            found = step
    return found


def provisioning_uri(secret: str, email: str) -> str:
    issuer = get_settings().mfa_issuer
    label = quote(f"{issuer}:{email}")
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}&algorithm=SHA1&digits={DIGITS}&period={PERIOD}"


def _fernet() -> Fernet:
    settings = get_settings()
    if settings.mfa_encryption_key is not None:
        return Fernet(settings.mfa_encryption_key.get_secret_value().encode())
    material = hashlib.sha256(b"aera-mfa-v1:" + settings.jwt_secret_key.get_secret_value().encode()).digest()
    return Fernet(base64.urlsafe_b64encode(material))


def encrypt_secret(secret: str) -> str:
    return _fernet().encrypt(secret.encode()).decode()


def decrypt_secret(token: str) -> str | None:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        return None
