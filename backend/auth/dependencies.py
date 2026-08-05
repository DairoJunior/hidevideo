"""FastAPI dependencies for authentication and authorization.

Also owns the single ``UserRepository`` instance. To switch to PostgreSQL,
change only ``get_user_repository()`` here (and provide the implementation).
"""

import logging
import os
import secrets
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import Depends, HTTPException, Request, status

from backend.auth import settings
from backend.auth.file_user_repository import FileUserRepository
from backend.auth.models import ROLE_ADMIN, User
from backend.auth.security import decode_token, hash_password
from backend.auth.user_repository import UserRepository

logger = logging.getLogger(__name__)

_repository: Optional[UserRepository] = None


def get_user_repository() -> UserRepository:
    """Return the process-wide user repository (local JSON file by default).

    When ``AUTH_DB_URL`` is set and a Postgres implementation is wired in, this
    is the single place to switch backends.
    """
    global _repository
    if _repository is None:
        # if settings.AUTH_DB_URL:
        #     from backend.auth.postgres_user_repository import PostgresUserRepository
        #     _repository = PostgresUserRepository(settings.AUTH_DB_URL)
        # else:
        _repository = FileUserRepository(settings.USERS_FILE)
    return _repository


def ensure_initial_admin() -> Optional[str]:
    """Seed the first admin account if no users exist.

    The initial credentials come from ``ADMIN_USERNAME`` / ``ADMIN_PASSWORD``
    env vars. If a password is not supplied, a strong random one is generated
    and logged ONCE so the operator can capture it. This avoids shipping a
    hardcoded default password.
    Returns the generated password if one was generated, else None.
    """
    repo = get_user_repository()
    if repo.count() > 0:
        return None

    username = os.environ.get("ADMIN_USERNAME", "admin").strip() or "admin"
    password = os.environ.get("ADMIN_PASSWORD", "").strip()
    generated = None
    if not password:
        password = secrets.token_urlsafe(12)
        generated = password

    admin = User(
        id=str(uuid.uuid4()),
        username=username,
        password_hash=hash_password(password),
        role=ROLE_ADMIN,
        created_at=datetime.now(timezone.utc).isoformat(),
        active=True,
    )
    repo.create(admin)
    if generated:
        logger.warning(
            "No users found. Created initial admin '%s' with a GENERATED "
            "password: %s  (set ADMIN_PASSWORD to control this)",
            username,
            generated,
        )
    else:
        logger.info("Created initial admin '%s' from ADMIN_PASSWORD.", username)
    return generated


# --- request-time dependencies -------------------------------------------
def _extract_token(request: Request) -> Optional[str]:
    # Prefer the httpOnly cookie; fall back to Authorization: Bearer for tooling.
    token = request.cookies.get(settings.COOKIE_NAME)
    if token:
        return token
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[len("Bearer ") :].strip()
    return None


def get_current_user(request: Request) -> User:
    """Resolve the authenticated user from the session cookie/token.

    Raises 401 if missing/invalid/expired, or if the account no longer exists
    or is inactive.
    """
    token = _extract_token(request)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated"
        )
    payload = decode_token(token)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session"
        )
    user = get_user_repository().get_by_id(payload.get("sub", ""))
    if not user or not user.active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Account not available"
        )
    return user


def get_optional_user(request: Request) -> Optional[User]:
    """Like ``get_current_user`` but returns None instead of raising."""
    try:
        return get_current_user(request)
    except HTTPException:
        return None


def require_admin(user: User = Depends(get_current_user)) -> User:
    """Ensure the current user has the admin role."""
    if not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Admin privileges required"
        )
    return user
