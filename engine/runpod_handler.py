"""Runpod Serverless adapter for HideVideo's provider-neutral worker tasks."""

from __future__ import annotations

import os
import tempfile
import threading
from pathlib import Path

from engine.callbacks import CallbackDeliveryError
from engine.media_tasks import run_media_task
from engine.storage.object_store import ObjectStore
from engine.worker_tasks import _prepare_pool, _run_job, _validate_upload

TARGETS = {"cpu", "cuda", "whisper", "validate", "media-cpu", "media-cuda"}
REQUIRED_ENV = (
    "R2_ENDPOINT_URL",
    "R2_BUCKET",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
    "HIDEVIDEO_API_BASE_URL",
    "HIDEVIDEO_INTERNAL_API_TOKEN",
    "HIDEVIDEO_MODEL_RELEASE",
)

_startup_lock = threading.Lock()
_prepared_pools: set[str] = set()


def _target() -> str:
    target = os.environ.get("HIDEVIDEO_WORKER_TARGET", "").strip()
    if target not in TARGETS:
        raise RuntimeError(
            "HIDEVIDEO_WORKER_TARGET must be one of " + ", ".join(sorted(TARGETS))
        )
    return target


def _validate_environment() -> None:
    missing = [name for name in REQUIRED_ENV if not os.environ.get(name)]
    if missing:
        raise RuntimeError("missing worker environment: " + ", ".join(missing))


def _prepare_for(target: str) -> None:
    pool = {"cpu": "cpu", "cuda": "cuda", "whisper": "whisper", "media-cuda": "cuda"}.get(target)
    if pool is None or pool in _prepared_pools:
        return
    with _startup_lock:
        if pool not in _prepared_pools:
            _prepare_pool(pool)
            _prepared_pools.add(pool)


def _worker_id(target: str, event: dict) -> str:
    request_id = str(event.get("id") or "unknown")[:24]
    return os.environ.get("HIDEVIDEO_WORKER_ID", f"runpod-{target}-{request_id}")


def _pipeline(payload: dict, worker_id: str) -> dict:
    return _run_job(
        job_id=str(payload["job_id"]),
        owner_id=str(payload["owner_id"]),
        video_id=str(payload["video_id"]),
        input_key=str(payload["input_key"]),
        config=dict(payload["config"]),
        attempt=int(payload.get("attempt", 0)),
        worker_id=worker_id,
    )


def _validation(payload: dict, worker_id: str) -> dict:
    return _validate_upload(
        upload_id=str(payload["upload_id"]),
        object_key=str(payload["object_key"]),
        kind=str(payload["kind"]),
        expected_size=int(payload["expected_size"]),
        worker_id=worker_id,
    )


def _media(payload: dict, worker_id: str) -> dict:
    task_id = str(payload["task_id"])
    with tempfile.TemporaryDirectory(prefix=f"media-{task_id}-") as workspace:
        return run_media_task(
            task_id=task_id,
            kind=str(payload["kind"]),
            params=dict(payload["params"]),
            worker_id=worker_id,
            object_store=ObjectStore.from_environment(),
            workspace=Path(workspace),
        )


def handler(event: dict) -> dict:
    """Translate one Runpod queue event into a provider-neutral worker task.

    CallbackDeliveryError is deliberately re-raised so Runpod retries work
    whose terminal callback could not land. Other application failures have
    already been reported to the control plane and return normally, avoiding
    an expensive duplicate GPU run.
    """
    _validate_environment()
    target = _target()
    payload = event.get("input")
    if not isinstance(payload, dict):
        return {"ok": False, "error": "input must be an object"}

    _prepare_for(target)
    worker_id = _worker_id(target, event)
    try:
        if target in {"cpu", "cuda", "whisper"}:
            result = _pipeline(payload, worker_id)
        elif target == "validate":
            result = _validation(payload, worker_id)
        else:
            result = _media(payload, worker_id)
    except CallbackDeliveryError:
        raise
    except Exception as error:
        return {"ok": False, "error": f"{type(error).__name__}: {error}"[:4000]}
    return {"ok": True, "result": result}


def main() -> None:
    import runpod

    runpod.serverless.start({"handler": handler})


if __name__ == "__main__":
    main()
