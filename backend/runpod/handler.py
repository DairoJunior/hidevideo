"""RunPod Serverless handler for signed Contabo bridge jobs."""

from __future__ import annotations

import json
import logging
import os
import uuid
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import requests

from backend.core.job_manager import Job, JobStatus
from backend.pipeline.orchestrator import run_pipeline
from backend.models.worker_readiness import preflight_process_capabilities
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
    # The server alone validates and mints claims. Workers receive an opaque,
    # job-scoped credential and must never need the global signing secret.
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
    claimed = False
    completion_started = False
    try:
        meta = requests.get(base, headers=headers, timeout=30)
        if meta.status_code == 409:
            detail = meta.json().get("detail", "")
            for state in ("processing", "completed", "blocked", "failed", "cancelled", "expired", "interrupted"):
                if detail == f"job_{state}":
                    return {"status": state, "job_id": job_id}
        meta.raise_for_status()
        record = meta.json()
        claimed = True
        worker_class = record["worker_class"]
        if worker_class not in {"gpu-video", "model-lab", "cpu-video"}:
            raise ValueError("invalid_server_worker_class")
        with requests.get(f"{base}/input", headers=headers, stream=True, timeout=120) as response:
            response.raise_for_status()
            with source.open("wb") as target:
                for chunk in response.iter_content(1024 * 1024):
                    if chunk:
                        target.write(chunk)
        _configure_worker_environment(int(os.environ.get("HIDEVIDEO_DEVICE_INDEX", "0")), worker_class)
        config = dict(record["config"])
        if config.get("hide_mode") == "hide_video_7":
            audio_path = workspace / "hide-audio.mp3"
            with requests.get(f"{base}/audio", headers=headers, stream=True, timeout=120) as response:
                response.raise_for_status()
                with audio_path.open("wb") as target:
                    for chunk in response.iter_content(1024 * 1024):
                        if chunk:
                            target.write(chunk)
            config["_hv7_audio_path"] = str(audio_path)
        preflight_process_capabilities(
            config, distributed=False, repository=None,
            model_root=os.environ.get("ADVERSARIAL_VIDEO_MODEL_DIR"),
            device_class="cpu" if worker_class == "cpu-video" else "gpu",
        )
        job = Job(
            job_id=job_id,
            video_id=str(record["video_id"]),
            owner_id=record.get("owner_id"),
            config=config,
            workspace_root=workspace,
            status=JobStatus.PROCESSING,
        )
        result = run_pipeline(job, str(source), manage_job_lifecycle=False)
        payload = dict(result)
        artifact_records = payload.pop("artifacts", [])
        output_path = Path(payload.get("output_path", job.output_video_path))
        if payload.get("terminal_state") == "blocked":
            completion_started = True
            response = requests.post(
                f"{base}/complete", headers=headers,
                data={"result_json": json.dumps(payload)},
                files={"output": ("blocked", b"")}, timeout=60,
            )
        else:
            with ExitStack() as stack:
                stream = stack.enter_context(output_path.open("rb"))
                artifact_manifest = []
                artifact_files = []
                for record in artifact_records:
                    artifact_path = Path(str(record.get("path", "")))
                    if not artifact_path.is_file():
                        raise FileNotFoundError("runpod_artifact_missing")
                    artifact_manifest.append({
                        "artifact_id": record.get("artifact_id"),
                        "filename": record.get("filename"),
                    })
                    artifact_stream = stack.enter_context(artifact_path.open("rb"))
                    artifact_files.append((
                        "artifacts",
                        (artifact_path.name, artifact_stream, "application/octet-stream"),
                    ))
                completion_started = True
                response = requests.post(
                    f"{base}/complete", headers=headers,
                    data={
                        "result_json": json.dumps(payload),
                        "artifact_manifest_json": json.dumps(artifact_manifest),
                    },
                    files=[
                        ("output", (output_path.name, stream, "application/octet-stream")),
                        *artifact_files,
                    ],
                    timeout=120,
                )
        response.raise_for_status()
        return {"status": response.json().get("status", "completed"), "job_id": job_id}
    except Exception as exc:
        logger.exception("RunPod bridge execution failed for job %s", job_id)
        if completion_started:
            # A timeout, lost response or parse error may follow a committed
            # completion. Do not turn that ambiguous success into a failure.
            return {"status": "unknown", "error": "bridge_completion_unconfirmed", "job_id": job_id}
        if claimed:
            try:
                requests.post(
                    f"{base}/fail", headers=headers,
                    data={"error": type(exc).__name__}, timeout=30,
                ).raise_for_status()
            except Exception:
                logger.exception("Unable to report RunPod bridge failure for job %s", job_id)
        return {"status": "error", "error": "bridge_execution_failed", "job_id": job_id}


def start_serverless() -> None:
    import runpod

    runpod.serverless.start({"handler": handle})


if __name__ == "__main__":
    start_serverless()
