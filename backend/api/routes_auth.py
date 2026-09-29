"""Authentication routes: login (with TOTP 2FA), logout, current user,
2FA enrollment, and admin user management."""

import base64
import io
import logging
import os
import uuid
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
import qrcode

from backend.auth import settings, totp, turnstile
from backend.auth.dependencies import (
    _extract_token,
    get_current_user,
    get_user_repository,
    require_admin,
)
from backend.auth.models import ALL_MODULES, ROLE_USER, VALID_ROLES, User
from backend.auth.rate_limit import rate_limiter
from backend.auth.security import (
    create_token,
    decode_token,
    hash_password,
    verify_password,
)
from backend.auth.token_denylist import revoke

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])

# Dummy hash used to equalize timing when a username does not exist.
_DUMMY_HASH = (
    "pbkdf2$200000$AAAAAAAAAAAAAAAAAAAAAA==$"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
)


# --- schemas --------------------------------------------------------------
class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)
    totp_code: Optional[str] = Field(default=None, max_length=8)
    turnstile_token: Optional[str] = Field(default=None, max_length=4096)


class CreateUserRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=256)
    role: str = Field(default=ROLE_USER)
    # HIDE VIDEO modules to grant. Empty = no modules (admin can grant later).
    allowed_modules: List[str] = Field(default_factory=list)


class UpdateModulesRequest(BaseModel):
    """Replace the set of HIDE VIDEO modules a user may access."""

    allowed_modules: List[str] = Field(default_factory=list)


class TotpVerifyRequest(BaseModel):
    code: str = Field(min_length=6, max_length=8)


# --- helpers --------------------------------------------------------------
def _clean_modules(modules: List[str]) -> List[str]:
    """Validate/normalize a requested module list.

    Keeps only known module ids, de-duplicates while preserving canonical
    order, and rejects anything unknown with a 422.
    """
    unknown = [m for m in modules if m not in ALL_MODULES]
    if unknown:
        raise HTTPException(
            status_code=422, detail=f"Unknown module(s): {', '.join(unknown)}"
        )
    return [m for m in ALL_MODULES if m in set(modules)]


def _client_ip(request: Request) -> str:
    if request.client:
        return request.client.host or ""
    return ""


def _validate_turnstile(token: Optional[str], remote_ip: str) -> None:
    """Enforce Turnstile only when production configuration enables it."""

    required = os.environ.get("TURNSTILE_REQUIRED", "0").strip().lower() in {
        "1", "true", "yes",
    }
    if required and not turnstile.verify_turnstile_token(token or "", remote_ip or None):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Não foi possível validar a verificação.",
        )


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=settings.COOKIE_NAME,
        value=token,
        max_age=settings.TOKEN_TTL_SECONDS,
        httponly=True,          # JS cannot read it -> mitigates XSS token theft
        samesite="strict",      # mitigates CSRF
        secure=settings.COOKIE_SECURE,  # set True behind HTTPS
        path="/",
    )


# --- login / logout -------------------------------------------------------
@router.post("/login")
async def login(payload: LoginRequest, request: Request, response: Response):
    ip = _client_ip(request)
    username = payload.username.strip()

    _validate_turnstile(payload.turnstile_token, ip)

    remaining = rate_limiter.is_locked(username, ip)
    if remaining > 0:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many attempts. Try again in {int(remaining)}s.",
        )

    repo = get_user_repository()
    user = repo.get_by_username(username)

    # Verify password (constant-ish timing even when the user is missing).
    password_ok = (
        verify_password(payload.password, user.password_hash)
        if user is not None
        else verify_password(payload.password, _DUMMY_HASH)
    )
    if user is None or not password_ok:
        rate_limiter.record_failure(username, ip)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    if not user.active:
        rate_limiter.record_failure(username, ip)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    # Second factor, if enabled for this user.
    if user.totp_enabled and user.totp_secret:
        if not payload.totp_code:
            # Signal the client to prompt for the 2FA code (no session issued).
            return {"twofa_required": True}
        if not totp.verify_code(user.totp_secret, payload.totp_code):
            rate_limiter.record_failure(username, ip)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid 2FA code"
            )

    rate_limiter.record_success(username, ip)
    token = create_token(user.id, user.username, user.role)
    _set_session_cookie(response, token)
    logger.info(
        "User '%s' logged in (role=%s, 2fa=%s)", user.username, user.role, user.totp_enabled
    )
    return {"user": user.public_dict()}


@router.post("/logout")
async def logout(request: Request, response: Response):
    # Revoke the current session token server-side so it cannot be reused
    # before its natural expiry (defense against leaked/stolen tokens).
    token = _extract_token(request)
    if token:
        payload = decode_token(token)
        if payload and payload.get("jti"):
            revoke(payload["jti"], int(payload.get("exp", 0)), payload.get("sub", ""))
    response.delete_cookie(key=settings.COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/me")
async def me(user: User = Depends(get_current_user)):
    return {"user": user.public_dict()}


# --- 2FA enrollment (self-service for the logged-in user) -----------------
@router.post("/2fa/setup")
async def totp_setup(user: User = Depends(get_current_user)):
    """Generate a TOTP secret and return the provisioning URI for a QR code.
    2FA is not active until confirmed via /2fa/verify."""
    if user.totp_enabled:
        raise HTTPException(status_code=400, detail="2FA already enabled")
    secret = totp.generate_secret()
    user.totp_secret = secret
    user.totp_enabled = False
    get_user_repository().update(user)
    uri = totp.provisioning_uri(secret, user.username)
    qr = qrcode.make(uri)
    buffer = io.BytesIO()
    qr.save(buffer, format="PNG")
    qr_data_uri = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
    return {"secret": secret, "otpauth_uri": uri, "qr_data_uri": qr_data_uri}


@router.post("/2fa/verify")
async def totp_verify(payload: TotpVerifyRequest, user: User = Depends(get_current_user)):
    """Confirm a code from the authenticator app and turn 2FA on."""
    if user.totp_enabled:
        raise HTTPException(status_code=400, detail="2FA already enabled")
    if not user.totp_secret:
        raise HTTPException(status_code=400, detail="Start 2FA setup first")
    if not totp.verify_code(user.totp_secret, payload.code):
        raise HTTPException(status_code=400, detail="Invalid code")
    user.totp_enabled = True
    get_user_repository().update(user)
    logger.info("User '%s' enabled 2FA", user.username)
    return {"ok": True, "totp_enabled": True}


@router.post("/2fa/disable")
async def totp_disable(payload: TotpVerifyRequest, user: User = Depends(get_current_user)):
    """Disable 2FA (requires a valid current code to prevent abuse)."""
    if not user.totp_enabled or not user.totp_secret:
        raise HTTPException(status_code=400, detail="2FA is not enabled")
    if not totp.verify_code(user.totp_secret, payload.code):
        raise HTTPException(status_code=400, detail="Invalid code")
    user.totp_enabled = False
    user.totp_secret = None
    get_user_repository().update(user)
    logger.info("User '%s' disabled 2FA", user.username)
    return {"ok": True, "totp_enabled": False}


# --- admin: user management ----------------------------------------------
@router.get("/users")
async def list_users(_: User = Depends(require_admin)):
    repo = get_user_repository()
    return {"users": [u.public_dict() for u in repo.list_users()]}


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_user(payload: CreateUserRequest, _: User = Depends(require_admin)):
    role = payload.role.strip().lower()
    if role not in VALID_ROLES:
        raise HTTPException(status_code=422, detail=f"Invalid role '{role}'")
    modules = _clean_modules(payload.allowed_modules)
    repo = get_user_repository()
    new_user = User(
        id=str(uuid.uuid4()),
        username=payload.username.strip(),
        password_hash=hash_password(payload.password),
        role=role,
        created_at=datetime.now(timezone.utc).isoformat(),
        active=True,
        allowed_modules=modules,
    )
    try:
        repo.create(new_user)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return {"user": new_user.public_dict()}


@router.patch("/users/{user_id}/modules")
async def update_user_modules(
    user_id: str,
    payload: UpdateModulesRequest,
    _: User = Depends(require_admin),
):
    """Replace the HIDE VIDEO modules a user may access.

    Admins always see every module regardless of what is stored, so this only
    meaningfully affects regular users. The stored list is still updated for
    admins to keep the data consistent.
    """
    modules = _clean_modules(payload.allowed_modules)
    repo = get_user_repository()
    target = repo.get_by_id(user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")
    target.allowed_modules = modules
    repo.update(target)
    logger.info("Admin updated modules for '%s': %s", target.username, modules)
    return {"user": target.public_dict()}


@router.delete("/users/{user_id}")
async def delete_user(user_id: str, admin: User = Depends(require_admin)):
    if user_id == admin.id:
        raise HTTPException(status_code=400, detail="You cannot delete your own account")
    repo = get_user_repository()
    if not repo.delete(user_id):
        raise HTTPException(status_code=404, detail="User not found")
    return {"ok": True}
