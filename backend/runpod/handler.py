"""RunPod Serverless handler for signed Contabo bridge jobs."""

from __future__ import annotations

import json
import logging
import os
import uuid
from pathlib import Path
from typing import Any

import requests

from backend.core.job_manager import Job, JobStatus
from backend.pipeline.orchestrator import run_pipeline
from backend.runpod.bridge import verify_claim
from backend.workers.runner import _configure_worker_environment

logger = logging.getLogger(__name__)


def _validate(event: dict[str, Any]) -> tuple[str, str, str, str] | dict[str, str]:
    payload = event.get("input") if isinstance(event, dict) else None
    if not isinstance(payload, dict):
        return {"status": "error", "error": "invalid_input"}
    try:
        job_id = str(uuid.UUID(str(payload.get("job_id", ""))))
    except (TypeError, ValueError, AttributeError):
        return {"status": "error", "error": "invalid_job_id"}
    bridge_url = str(payload.get("bridge_url", "")).strip().rstrip("/")
    token = str(payload.get("bridge_token", "")).strip()
    worker_class = str(payload.get("worker_class", "")).strip()
    if not bridge_url or not token or worker_class not in {"gpu-video", "model-lab", "cpu-video"}:
        return {"status": "error", "error": "invalid_bridge_config"}
    secret = os.environ.get("RUNPOD_BRIDGE_SIGNING_SECRET", "").strip()
    claim = verify_claim(secret, token, job_id) if secret else None
    if not claim or claim.get("worker_class") != worker_class:
        return {"status": "error", "error": "invalid_bridge_token", "job_id": job_id}
    return job_id, worker_class, bridge_url, token


def handle(event: dict[str, Any]) -> dict[str, Any]:
    validated = _validate(event)
    if isinstance(validated, dict):
        return validated
    job_id, worker_class, bridge_url, token = validated
    headers = {"X-HideVideo-Bridge-Token": token}
    base = f"{bridge_url}/api/internal/runpod/jobs/{job_id}"
    workspace = Path(os.environ.get("HIDEVIDEO_WORKER_WORKSPACE", "/data/work")) / job_id
    workspace.mkdir(parents=True, exist_ok=True)
    source = workspace / "input"
    try:
        meta = requests.get(base, headers=headers, timeout=30)
        meta.raise_for_status()
        record = meta.json()
        with requests.get(f"{base}/input", headers=headers, stream=True, timeout=120) as response:
            response.raise_for_status()
            with source.open("wb") as target:
                for chunk in response.iter_content(1024 * 1024):
                    if chunk:
                        target.write(chunk)
        _configure_worker_environment(int(os.environ.get("HIDEVIDEO_DEVICE_INDEX", "0")), worker_class)
        job = Job(
            job_id=job_id,
            video_id=str(record["video_id"]),
            owner_id=record.get("owner_id"),
            config=dict(record["config"]),
            workspace_root=workspace,
            status=JobStatus.PROCESSING,
        )
        result = run_pipeline(job, str(source), manage_job_lifecycle=False)
        payload = dict(result)
        output_path = Path(payload.get("output_path", job.output_video_path))
        if payload.get("terminal_state") == "blocked":
            response = requests.post(
                f"{base}/complete", headers=headers,
                data={"result_json": json.dumps(payload)},
                files={"output": ("blocked", b"")}, timeout=60,
            )
        else:
            with output_path.open("rb") as stream:
                response = requests.post(
                    f"{base}/complete", headers=headers,
                    data={"result_json": json.dumps(payload)},
                    files={"output": (output_path.name, stream, "application/octet-stream")},
                    timeout=120,
                )
        response.raise_for_status()
        return {"status": response.json().get("status", "completed"), "job_id": job_id}
    except Exception:
        logger.exception("RunPod bridge execution failed for job %s", job_id)
        return {"status": "error", "error": "bridge_execution_failed", "job_id": job_id}


def start_serverless() -> None:
    import runpod

    runpod.serverless.start({"handler": handle})


if __name__ == "__main__":
    start_serverless()
