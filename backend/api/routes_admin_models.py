"""Administrator-only model release health and promotion controls."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from backend.auth.dependencies import require_admin
from backend.auth.models import User
from backend.models.artifact_repository import PostgresModelRepository
from backend.persistence.database import get_database

router = APIRouter(prefix="/api/admin/models", tags=["admin-models"])


class ReleaseAction(BaseModel):
    release_id: str
    confirmation: str = Field(max_length=16)


def _repository():
    return PostgresModelRepository(get_database())


def _safe_release(row):
    return {
        key: row.get(key)
        for key in ("id", "release", "status", "active", "artifact_count", "total_size_bytes", "created_at", "promoted_at")
    }


def _safe_worker(row):
    return {
        "worker_id": str(row.get("worker_id", ""))[:128],
        "model_key": str(row.get("model_key", ""))[:96],
        "version": str(row.get("version", ""))[:64],
        "state": str(row.get("state", "blocked"))[:16],
        "message": str(row.get("message", ""))[:500],
        "verified_at": row.get("verified_at"),
        "last_heartbeat": row.get("last_heartbeat"),
    }


def _safe_event(row):
    return {
        key: row.get(key)
        for key in ("id", "release_id", "event_type", "worker_id", "created_at")
    }


def require_same_origin(request: Request) -> None:
    origin = request.headers.get("origin", "")
    expected = f"{request.url.scheme}://{request.url.netloc}"
    if not origin or origin.rstrip("/") != expected.rstrip("/"):
        raise HTTPException(status_code=403, detail="Origem inválida")


@router.get("")
async def get_model_status(repository=Depends(_repository), _admin: User = Depends(require_admin)):
    return {
        "releases": [_safe_release(row) for row in repository.list_releases()],
        "workers": [_safe_worker(row) for row in repository.worker_inventory()],
        "events": [_safe_event(row) for row in repository.events(50)],
    }


def _validate_action(payload: ReleaseAction, admin: User, expected: str) -> UUID:
    if not admin.totp_enabled:
        raise HTTPException(status_code=403, detail="Ative o 2FA antes de alterar modelos")
    if payload.confirmation != expected:
        raise HTTPException(status_code=400, detail="Confirmação inválida")
    try:
        return UUID(payload.release_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Release inválida") from exc


@router.post("/promote")
async def promote_model_release(payload: ReleaseAction, repository=Depends(_repository), admin: User = Depends(require_admin), _origin=Depends(require_same_origin)):
    release_id = _validate_action(payload, admin, "PROMOVER")
    repository.promote_release(release_id, UUID(admin.id))
    return {"ok": True}


@router.post("/rollback")
async def rollback_model_release(payload: ReleaseAction, repository=Depends(_repository), admin: User = Depends(require_admin), _origin=Depends(require_same_origin)):
    release_id = _validate_action(payload, admin, "REVERTER")
    repository.rollback_release(release_id, UUID(admin.id))
    return {"ok": True}
