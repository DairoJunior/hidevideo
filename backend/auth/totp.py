"""TOTP (RFC 6238) two-factor authentication using only the standard library.

Compatible with Google Authenticator, Authy, 1Password, etc. Codes are 6-digit
and rotate every 30 seconds. Verification allows +/-1 time step to tolerate
clock drift.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

_DIGITS = 6
_PERIOD = 30
_VALID_WINDOW = 1  # accept previous/next step for clock drift


def generate_secret() -> str:
    """Return a new random base32 secret (no padding) for an authenticator app."""
    raw = secrets.token_bytes(20)  # 160-bit, recommended for SHA1 TOTP
    return base64.b32encode(raw).decode("ascii").rstrip("=")


def _hotp(secret_b32: str, counter: int) -> str:
    # Re-pad base32 (authenticator secrets are stored without padding).
    padding = "=" * (-len(secret_b32) % 8)
    key = base64.b32decode(secret_b32.upper() + padding)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % (
        10 ** _DIGITS
    )
    return str(code_int).zfill(_DIGITS)


def verify_code(secret_b32: str, code: str, at: float | None = None) -> bool:
    """Constant-time check of a submitted TOTP code within the drift window."""
    if not secret_b32 or not code:
        return False
    code = code.strip().replace(" ", "")
    if len(code) != _DIGITS or not code.isdigit():
        return False
    now = int(at if at is not None else time.time())
    counter = now // _PERIOD
    for offset in range(-_VALID_WINDOW, _VALID_WINDOW + 1):
        candidate = _hotp(secret_b32, counter + offset)
        if hmac.compare_digest(candidate, code):
            return True
    return False


def provisioning_uri(secret_b32: str, username: str, issuer: str = "AdvVideoTool") -> str:
    """Return an otpauth:// URI to render as a QR code in an authenticator app."""
    label = quote(f"{issuer}:{username}")
    params = f"secret={secret_b32}&issuer={quote(issuer)}&digits={_DIGITS}&period={_PERIOD}"
    return f"otpauth://totp/{label}?{params}"
