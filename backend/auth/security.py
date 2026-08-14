"""Password hashing and token signing using only the Python standard library.

- Passwords: PBKDF2-HMAC-SHA256 with a per-password random salt.
- Tokens: compact JWT-like tokens signed with HMAC-SHA256 (HS256).

No third-party crypto dependencies are required. If bcrypt/PyJWT are added
later, only this module needs to change.
"""

import base64
import hashlib
import hmac
import json
import secrets
import time
import uuid
from typing import Optional, Tuple

from backend.auth import settings

# --- password hashing -----------------------------------------------------
_PBKDF2_ALGO = "sha256"
_PBKDF2_ITERATIONS = 200_000
_PBKDF2_DKLEN = 32
_SALT_BYTES = 16


def hash_password(password: str) -> str:
    """Return an encoded hash string: ``pbkdf2$<iters>$<salt_b64>$<hash_b64>``."""
    salt = secrets.token_bytes(_SALT_BYTES)
    dk = hashlib.pbkdf2_hmac(
        _PBKDF2_ALGO, password.encode("utf-8"), salt, _PBKDF2_ITERATIONS, dklen=_PBKDF2_DKLEN
    )
    return "pbkdf2${}${}${}".format(
        _PBKDF2_ITERATIONS,
        base64.b64encode(salt).decode("ascii"),
        base64.b64encode(dk).decode("ascii"),
    )


def verify_password(password: str, encoded: str) -> bool:
    """Constant-time verification of a password against an encoded hash."""
    try:
        scheme, iters_s, salt_b64, hash_b64 = encoded.split("$")
        if scheme != "pbkdf2":
            return False
        iters = int(iters_s)
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
    except (ValueError, TypeError):
        return False
    dk = hashlib.pbkdf2_hmac(
        _PBKDF2_ALGO, password.encode("utf-8"), salt, iters, dklen=len(expected)
    )
    return hmac.compare_digest(dk, expected)


# --- JWT (HS256) ----------------------------------------------------------
def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def create_token(
    user_id: str,
    username: str,
    role: str,
    *,
    ttl_seconds: Optional[int] = None,
    client_type: str = "web",
    session_id: Optional[str] = None,
) -> str:
    """Create a signed HS256 token carrying the user's id, name and role."""
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": user_id,
        "username": username,
        "role": role,
        "iat": now,
        "exp": now + (settings.TOKEN_TTL_SECONDS if ttl_seconds is None else ttl_seconds),
        "client_type": client_type,
        # Unique token id so a specific session can be revoked at logout.
        "jti": uuid.uuid4().hex,
    }
    if session_id:
        payload["desktop_session_id"] = session_id
    segments = [
        _b64url_encode(json.dumps(header, separators=(",", ":")).encode()),
        _b64url_encode(json.dumps(payload, separators=(",", ":")).encode()),
    ]
    signing_input = ".".join(segments).encode("ascii")
    signature = hmac.new(settings.get_secret_key(), signing_input, hashlib.sha256).digest()
    segments.append(_b64url_encode(signature))
    return ".".join(segments)


def decode_token(token: str) -> Optional[dict]:
    """Validate signature + expiry and return the payload, or None if invalid."""
    try:
        header_b64, payload_b64, sig_b64 = token.split(".")
    except ValueError:
        return None
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(
        settings.get_secret_key(), signing_input, hashlib.sha256
    ).digest()
    try:
        actual_sig = _b64url_decode(sig_b64)
    except Exception:
        return None
    if not hmac.compare_digest(expected_sig, actual_sig):
        return None
    try:
        payload = json.loads(_b64url_decode(payload_b64))
    except Exception:
        return None
    if int(payload.get("exp", 0)) < int(time.time()):
        return None
    # Reject tokens explicitly revoked at logout. Imported lazily to avoid a
    # circular import (the denylist module only depends on settings).
    from backend.auth.token_denylist import is_revoked

    if is_revoked(payload.get("jti", "")):
        return None
    return payload
