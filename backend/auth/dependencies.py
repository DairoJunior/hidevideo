"""FastAPI dependencies for authentication and authorization.

Also owns the mandatory PostgreSQL ``UserRepository`` instance.
"""

import json
import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import Depends, HTTPException, Request, status

from backend.auth import settings
from backend.auth.models import ALL_MODULES, ROLE_ADMIN, User
from backend.auth.postgres_user_repository import PostgresUserRepository
from backend.auth.security import decode_token, hash_password
from backend.auth.desktop_session_repository import DesktopSessionRepository
from backend.auth.user_repository import UserRepository
from backend.persistence.database import get_database

logger = logging.getLogger(__name__)

_repository: Optional[UserRepository] = None


def get_user_repository() -> UserRepository:
    """Return the process-wide mandatory PostgreSQL repository."""
    global _repository
    if _repository is None:
        _repository = PostgresUserRepository(get_database())
    return _repository


def ensure_initial_admin() -> Optional[str]:
    """Seed the first admin account if no users exist.

    The initial credentials come from ``ADMIN_USERNAME`` / ``ADMIN_PASSWORD``
    env vars. A password is mandatory: reusable administrator credentials are
    never generated into application logs.
    """
    repo = get_user_repository()
    if repo.count() > 0:
        return None

    username = os.environ.get("ADMIN_USERNAME", "admin").strip() or "admin"
    password = os.environ.get("ADMIN_PASSWORD", "").strip()
    if not password:
        raise RuntimeError(
            "ADMIN_PASSWORD is required when creating the initial administrator"
        )

    admin = User(
        id=str(uuid.uuid4()),
        username=username,
        password_hash=hash_password(password),
        role=ROLE_ADMIN,
        created_at=datetime.now(timezone.utc).isoformat(),
        active=True,
    )
    repo.create(admin)
    logger.info("Created initial admin '%s' from protected configuration.", username)
    return None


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


def require_active_desktop_session(payload, user_id, repository=None, now=None):
    """Bind a desktop bearer token to its revocable persisted session."""
    if payload.get("client_type") != "desktop":
        return None
    session_id = payload.get("desktop_session_id", "")
    try:
        uuid.UUID(session_id)
    except (TypeError, ValueError):
        raise ValueError("desktop_session_inactive")
    repository = repository or DesktopSessionRepository(get_database())
    row = repository.get_session(session_id, user_id)
    now = now or datetime.now(timezone.utc)
    if (
        not row
        or row.get("state") != "active"
        or row.get("revoked_at") is not None
        or row.get("expires_at") is None
        or row["expires_at"] <= now
    ):
        raise ValueError("desktop_session_inactive")
    return None


def get_current_user(request: Request) -> User:
    """Resolve the authenticated user from the session cookie/token.

    Raises 401 if missing/invalid/expired, or if the account no longer exists
    or is inactive.
    """
    if getattr(request.state, "desktop_launch_authenticated", False):
        try:
            value = json.loads(os.environ.get("HIDEVIDEO_DESKTOP_USER_JSON", ""))
            if not value.get("active", False):
                raise ValueError("inactive")
            uuid.UUID(value["id"])
            if value.get("role") not in {"admin", "user"}:
                raise ValueError("role")
            allowed = [module for module in value.get("allowed_modules", []) if module in ALL_MODULES]
            return User(
                id=value["id"], username=value["username"], password_hash="",
                role=value["role"], active=True, allowed_modules=allowed,
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Desktop account context is unavailable",
            )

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
    try:
        require_active_desktop_session(payload, user.id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Desktop session is no longer active",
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
