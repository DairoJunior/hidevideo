"""Web-to-desktop authorization endpoints with no browser token exposure."""

import html
from pathlib import Path
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Query, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from backend.auth import settings
from backend.auth.dependencies import get_current_user, get_user_repository
from backend.auth.desktop_pairing import DesktopPairingService
from backend.auth.desktop_session_repository import DesktopSessionRepository
from backend.auth.models import User
from backend.config import DESKTOP_PAIRING_ENABLED
from backend.persistence.database import get_database


router = APIRouter(tags=["desktop-auth"])
_template = Path(__file__).parents[2] / "frontend" / "desktop-authorize.html"


class ChallengeRequest(BaseModel):
    code: str = Field(min_length=40, max_length=256)


class ExchangeRequest(BaseModel):
    code: str = Field(min_length=40, max_length=256)
    verifier: str = Field(min_length=43, max_length=128)
    state: str = Field(min_length=43, max_length=128)
    callback_uri: str = Field(min_length=20, max_length=256)
    signature: str = Field(min_length=80, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=40, max_length=256)
    session_id: str = Field(min_length=36, max_length=36)
    signature: str = Field(min_length=80, max_length=128)


class LogoutRequest(BaseModel):
    session_id: str = Field(min_length=36, max_length=36)


def desktop_pairing_service():
    if not DESKTOP_PAIRING_ENABLED:
        raise HTTPException(status_code=503, detail="Desktop pairing is unavailable")
    return DesktopPairingService(
        DesktopSessionRepository(get_database()),
        user_loader=get_user_repository().get_by_id,
        secret_key=settings.get_secret_key(),
    )


def _failure(error):
    if isinstance(error, HTTPException):
        raise error
    if isinstance(error, ValueError):
        raise HTTPException(status_code=400, detail="Desktop authorization failed")
    raise HTTPException(status_code=503, detail="Desktop authorization unavailable")


def _no_store(payload, status_code=200):
    response = JSONResponse(payload, status_code=status_code)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.get("/desktop/authorize", response_class=HTMLResponse)
async def authorization_page(
    pkce_challenge: str = Query(min_length=43, max_length=43),
    public_key: str = Query(min_length=43, max_length=43),
    state_hash: str = Query(min_length=64, max_length=64),
    callback_uri: str = Query(min_length=20, max_length=256),
    client_name: str = Query(min_length=1, max_length=128),
    user: User = Depends(get_current_user),
    service=Depends(desktop_pairing_service),
):
    del service
    values = {
        "pkce_challenge": pkce_challenge,
        "public_key": public_key,
        "state_hash": state_hash,
        "callback_uri": callback_uri,
        "client_name": client_name,
        "username": user.username,
    }
    page = _template.read_text(encoding="utf-8")
    for key, value in values.items():
        page = page.replace("{{" + key + "}}", html.escape(value, quote=True))
    response = HTMLResponse(page)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.post("/desktop/authorize")
async def confirm_authorization(
    pkce_challenge: str = Form(..., min_length=43, max_length=43),
    public_key: str = Form(..., min_length=43, max_length=43),
    state_hash: str = Form(..., min_length=64, max_length=64),
    callback_uri: str = Form(..., min_length=20, max_length=256),
    client_name: str = Form(..., min_length=1, max_length=128),
    user: User = Depends(get_current_user),
    service=Depends(desktop_pairing_service),
):
    try:
        result = await run_in_threadpool(
            service.authorize,
            user=user,
            pkce_challenge=pkce_challenge,
            public_key=public_key,
            state_hash=state_hash,
            callback_uri=callback_uri,
            client_name=client_name,
        )
    except Exception as error:
        return _failure(error)
    location = callback_uri + "?" + urlencode({"code": result["code"], "state": state_hash})
    response = RedirectResponse(location, status_code=status.HTTP_303_SEE_OTHER)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.post("/api/desktop/token/challenge")
async def token_challenge(payload: ChallengeRequest, service=Depends(desktop_pairing_service)):
    try:
        nonce = await run_in_threadpool(service.challenge, payload.code)
        return _no_store({"nonce": nonce})
    except Exception as error:
        return _failure(error)


@router.post("/api/desktop/token")
async def exchange_token(payload: ExchangeRequest, service=Depends(desktop_pairing_service)):
    try:
        result = await run_in_threadpool(
            service.exchange,
            code=payload.code,
            verifier=payload.verifier,
            state=payload.state,
            callback_uri=payload.callback_uri,
            signature=payload.signature,
        )
        return _no_store(result)
    except Exception as error:
        return _failure(error)


@router.post("/api/desktop/refresh")
async def refresh_token(payload: RefreshRequest, service=Depends(desktop_pairing_service)):
    try:
        result = await run_in_threadpool(
            service.refresh, payload.refresh_token, payload.session_id, payload.signature
        )
        return _no_store(result)
    except Exception as error:
        return _failure(error)


@router.post("/api/desktop/logout")
async def desktop_logout(
    payload: LogoutRequest,
    user: User = Depends(get_current_user),
    service=Depends(desktop_pairing_service),
):
    try:
        await run_in_threadpool(service.revoke, payload.session_id, user.id)
        return _no_store({"ok": True})
    except Exception as error:
        return _failure(error)


@router.get("/api/desktop/sessions")
async def desktop_sessions(
    user: User = Depends(get_current_user), service=Depends(desktop_pairing_service)
):
    try:
        rows = await run_in_threadpool(service.list_sessions, user.id)
        return _no_store({"sessions": rows})
    except Exception as error:
        return _failure(error)


@router.delete("/api/desktop/sessions/{session_id}")
async def revoke_desktop_session(
    session_id: str,
    user: User = Depends(get_current_user),
    service=Depends(desktop_pairing_service),
):
    try:
        await run_in_threadpool(service.revoke, session_id, user.id)
        return _no_store({"ok": True})
    except Exception as error:
        return _failure(error)
