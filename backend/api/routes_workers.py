"""Admin-only worker and queue telemetry."""

from fastapi import APIRouter, Depends

from backend.auth.dependencies import require_admin
from backend.auth.models import User
from backend.persistence.database import get_database
from backend.storage.job_repository import PostgresJobRepository

router = APIRouter()


def _worker_repository():
    return PostgresJobRepository(get_database())


@router.get("/api/admin/workers")
async def get_workers(
    repository=Depends(_worker_repository),
    _admin: User = Depends(require_admin),
):
    return repository.worker_status()
