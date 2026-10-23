"""Liveness and dependency readiness endpoints."""

from fastapi import APIRouter, Response, status

from backend.persistence.database import get_database
from backend.config import (
    DESKTOP_PAIRING_ENABLED,
    DIRECT_R2_UPLOAD_ENABLED,
    SELF_HOSTED_PROCESSING_ENABLED,
)
from backend.core.self_hosted_runtime import self_hosted_readiness

router = APIRouter()


@router.get("/health/live")
def live():
    return {"status": "alive"}


@router.get("/health/ready")
def ready(response: Response):
    database = get_database().check_ready()
    runtime = self_hosted_readiness() if SELF_HOSTED_PROCESSING_ENABLED else None
    ready_now = database.ready and (runtime is None or runtime.ready)
    if not ready_now:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    payload = {
        "ready": ready_now,
        "reason": database.reason if not database.ready else (
            runtime.reason if runtime is not None else database.reason
        ),
        "revision": database.revision,
        "direct_r2_upload": DIRECT_R2_UPLOAD_ENABLED,
        "desktop_pairing": DESKTOP_PAIRING_ENABLED,
    }
    if runtime is not None:
        payload.update(
            processing_backend=runtime.backend,
            storage_backend=runtime.storage,
        )
    return payload
