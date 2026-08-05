"""Auth configuration and secret management.

Security notes:
- The JWT signing secret is NEVER hardcoded. It is read from the ``AUTH_SECRET_KEY``
  environment variable when set; otherwise a strong random key is generated once
  and persisted to a local file with owner-only permissions (0600). That file and
  the users store are git-ignored.
- Rotating the secret invalidates all existing sessions (users must log in again).
"""

from __future__ import annotations

import os
import secrets
import stat
from pathlib import Path
from typing import Optional

from backend.config import BACKEND_DIR

# Directory holding auth data (users store + secret). Git-ignored.
AUTH_DATA_DIR = Path(
    os.environ.get("AUTH_DATA_DIR", BACKEND_DIR / "auth" / "data")
)
AUTH_DATA_DIR.mkdir(parents=True, exist_ok=True)

# Where the local user store lives (used by FileUserRepository).
USERS_FILE = Path(os.environ.get("AUTH_USERS_FILE", AUTH_DATA_DIR / "users.json"))

# Optional PostgreSQL DSN. When set, the app can be switched to Postgres.
AUTH_DB_URL = os.environ.get("AUTH_DB_URL", "").strip()

# Session token lifetime.
TOKEN_TTL_SECONDS = int(os.environ.get("AUTH_TOKEN_TTL", str(12 * 60 * 60)))  # 12h

# Cookie settings.
COOKIE_NAME = os.environ.get("AUTH_COOKIE_NAME", "adv_session")
# Set AUTH_COOKIE_SECURE=1 when serving over HTTPS.
COOKIE_SECURE = os.environ.get("AUTH_COOKIE_SECURE", "0") == "1"

_SECRET_FILE = AUTH_DATA_DIR / "secret.key"
_cached_secret: bytes | None = None


def get_secret_key() -> bytes:
    """Return the HMAC signing secret as bytes, generating/persisting if needed."""
    global _cached_secret
    if _cached_secret is not None:
        return _cached_secret

    env_secret = os.environ.get("AUTH_SECRET_KEY", "").strip()
    if env_secret:
        _cached_secret = env_secret.encode("utf-8")
        return _cached_secret

    if _SECRET_FILE.exists():
        _cached_secret = _SECRET_FILE.read_bytes().strip()
        if _cached_secret:
            return _cached_secret

    # Generate a fresh strong secret and persist with owner-only permissions.
    secret = secrets.token_urlsafe(48).encode("utf-8")
    _SECRET_FILE.write_bytes(secret)
    try:
        os.chmod(_SECRET_FILE, stat.S_IRUSR | stat.S_IWUSR)  # 0600
    except OSError:
        pass
    _cached_secret = secret
    return _cached_secret
