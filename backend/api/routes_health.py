"""Liveness and dependency readiness endpoints."""

from fastapi import APIRouter, Response, status

from backend.persistence.database import get_database
from backend.config import DESKTOP_PAIRING_ENABLED, DIRECT_R2_UPLOAD_ENABLED

router = APIRouter()


@router.get("/health/live")
def live():
    return {"status": "alive"}


@router.get("/health/ready")
def ready(response: Response):
    readiness = get_database().check_ready()
    if not readiness.ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "ready": readiness.ready,
        "reason": readiness.reason,
        "revision": readiness.revision,
        "direct_r2_upload": DIRECT_R2_UPLOAD_ENABLED,
        "desktop_pairing": DESKTOP_PAIRING_ENABLED,
    }
