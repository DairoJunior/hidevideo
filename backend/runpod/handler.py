"""RunPod Serverless entrypoint for one leased GPU job per invocation."""

from __future__ import annotations

import logging
import os
import uuid
from typing import Any

from backend.workers.runner import (
    WorkerRunner,
    _configure_worker_environment,
    _run_job_pipeline,
    resolve_worker_capabilities,
)

logger = logging.getLogger(__name__)

_REQUIRED_ENV = (
    "DATABASE_URL",
    "R2_ENDPOINT_URL",
    "R2_BUCKET",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
)


def _validate_input(event: dict[str, Any]) -> tuple[str, str] | dict[str, str]:
    if not isinstance(event, dict) or not isinstance(event.get("input"), dict):
        return {"status": "error", "error": "invalid_input"}
    payload = event["input"]
    try:
        job_id = str(uuid.UUID(str(payload.get("job_id", ""))))
    except (TypeError, ValueError, AttributeError):
        return {"status": "error", "error": "invalid_job_id"}
    worker_class = str(payload.get("worker_class", "model-lab"))
    try:
        resolve_worker_capabilities(worker_class)
    except ValueError:
        return {"status": "error", "error": "unsupported_worker_class"}
    return job_id, worker_class


def _missing_environment() -> tuple[str, ...]:
    return tuple(name for name in _REQUIRED_ENV if not os.environ.get(name, "").strip())


def _build_runner(worker_class: str) -> WorkerRunner:
    """Build the existing lease/R2/pipeline runner inside the GPU container."""
    worker_id = os.environ.get("HIDEVIDEO_WORKER_ID", "runpod-serverless-01").strip()
    device_index = int(os.environ.get("HIDEVIDEO_DEVICE_INDEX", "0"))
    _configure_worker_environment(device_index, worker_class)

    from backend.core.device import empty_cache
    from backend.models.artifact_repository import PostgresModelRepository
    from backend.models.worker_readiness import prepare_worker_models
    from backend.persistence.database import get_database
    from backend.storage.job_repository import PostgresJobRepository
    from backend.storage.object_store import ObjectStore
    from backend.storage.upload_repository import UploadRepository

    database = get_database()
    store = ObjectStore.from_environment()
    readiness = prepare_worker_models(
        worker_id=worker_id,
        object_store=store,
        model_repository=PostgresModelRepository(database),
    )
    return WorkerRunner(
        worker_id=worker_id,
        job_repository=PostgresJobRepository(database),
        upload_repository=UploadRepository(database),
        object_store=store,
        pipeline=lambda job, source, workspace: _run_job_pipeline(job, source, workspace),
        workspace_root=os.environ.get("HIDEVIDEO_WORKER_WORKSPACE", "/workspace/hidevideo"),
        empty_device_cache=empty_cache,
        readiness=readiness,
        worker_class=worker_class,
        allowed_modules=resolve_worker_capabilities(worker_class).allowed_modules,
    )


def handle(event: dict[str, Any]) -> dict[str, Any]:
    """Validate and execute one targeted job without returning media bytes."""
    validated = _validate_input(event)
    if isinstance(validated, dict):
        return validated
    job_id, worker_class = validated
    if _missing_environment():
        return {"status": "error", "error": "worker_not_configured", "job_id": job_id}
    try:
        worked = _build_runner(worker_class).run_job(job_id)
    except Exception:
        logger.error("RunPod worker execution failed for job %s", job_id)
        return {"status": "error", "error": "worker_execution_failed", "job_id": job_id}
    return {
        "status": "completed" if worked else "not_found",
        "job_id": job_id,
    }


def start_serverless() -> None:
    """Start the RunPod request loop; importing this module has no side effect."""
    import runpod

    runpod.serverless.start({"handler": handle})


if __name__ == "__main__":
    start_serverless()
