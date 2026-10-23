"""RunPod Serverless handler for signed Contabo bridge jobs."""

from __future__ import annotations

import json
import logging
import math
import os
import time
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


class StaleRunPodAttempt(RuntimeError):
    """Stop an obsolete worker without mutating the job's current attempt."""


class BridgeProgressReporter:
    """Publish bounded, monotonic progress without flooding the bridge."""

    def __init__(
        self, base_url: str, headers: dict[str, str], attempt_id: str, *,
        clock=time.monotonic, post=None,
    ) -> None:
        self.base_url = base_url
        self.headers = headers
        self.attempt_id = str(uuid.UUID(str(attempt_id)))
        self.clock = clock
        self.post = post or requests.post
        self.last_percent: int | None = None
        self.last_stage: str | None = None
        self.last_sent_at: float | None = None

    def __call__(
        self, percent: float, message: str = "", frame_current: int = 0,
        frame_total: int = 0,
    ) -> None:
        value = float(percent)
        if not math.isfinite(value):
            raise ValueError("progress must be finite")
        value = int(min(99.0, max(0.0, value)))
        if self.last_percent is not None:
            value = max(value, self.last_percent)
        stage = str(message or "")[:128]
        now = self.clock()
        should_send = (
            self.last_percent is None
            or stage != self.last_stage
            or value - self.last_percent >= 1.0
            or self.last_sent_at is None
            or now - self.last_sent_at >= 2.0
        )
        if not should_send:
            return
        payload = {
            "attempt_id": self.attempt_id,
            "progress": value,
            "stage": stage,
            "message": str(message or "")[:256],
            "frame_current": max(0, int(frame_current)),
            "frame_total": max(0, int(frame_total)),
        }
        try:
            response = self.post(
                f"{self.base_url}/progress", headers=self.headers, json=payload, timeout=10,
            )
            if response.status_code == 409:
                try:
                    detail = response.json().get("detail")
                except (AttributeError, TypeError, ValueError):
                    detail = None
                if detail == "stale_attempt":
                    raise StaleRunPodAttempt("stale_attempt")
            response.raise_for_status()
        except StaleRunPodAttempt:
            raise
        except requests.RequestException as exc:
            logger.warning("Unable to report RunPod progress: %s", type(exc).__name__)
            return
        self.last_percent = value
        self.last_stage = stage
        self.last_sent_at = now


def _validate(event: dict[str, Any]) -> tuple[str, str, str, str, str] | dict[str, str]:
    payload = event.get("input") if isinstance(event, dict) else None
    if not isinstance(payload, dict):
        return {"status": "error", "error": "invalid_input"}
    try:
        job_id = str(uuid.UUID(str(payload.get("job_id", ""))))
    except (TypeError, ValueError, AttributeError):
        return {"status": "error", "error": "invalid_job_id"}
    try:
        attempt_id = str(uuid.UUID(str(payload.get("attempt_id", ""))))
    except (TypeError, ValueError, AttributeError):
        return {"status": "error", "error": "invalid_attempt_id"}
    bridge_url = str(payload.get("bridge_url", "")).strip().rstrip("/")
    token = str(payload.get("bridge_token", "")).strip()
    worker_class = str(payload.get("worker_class", "")).strip()
    if not bridge_url or not token or worker_class not in {"gpu-video", "model-lab", "cpu-video"}:
        return {"status": "error", "error": "invalid_bridge_config"}
    # The server alone validates and mints claims. Workers receive an opaque,
    # job-scoped credential and must never need the global signing secret.
    return job_id, attempt_id, worker_class, bridge_url, token


def handle(event: dict[str, Any]) -> dict[str, Any]:
    validated = _validate(event)
    if isinstance(validated, dict):
        return validated
    job_id, attempt_id, worker_class, bridge_url, token = validated
    headers = {"X-HideVideo-Bridge-Token": token}
    base = f"{bridge_url}/api/internal/runpod/jobs/{job_id}"
    progress = BridgeProgressReporter(base, headers, attempt_id)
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
        if str(record.get("attempt_id", "")) != attempt_id:
            raise ValueError("invalid_server_attempt_id")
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
        result = run_pipeline(
            job, str(source), progress_callback=progress,
            manage_job_lifecycle=False,
        )
        payload = dict(result)
        artifact_records = payload.pop("artifacts", [])
        output_path = Path(
            payload.get("output_path")
            or payload.get("output_image")
            or payload.get("output_video")
            or job.output_video_path
        )
        for private_output_key in ("output_path", "output_image", "output_video"):
            payload.pop(private_output_key, None)
        if payload.get("terminal_state") == "blocked":
            completion_started = True
            response = requests.post(
                f"{base}/complete", headers=headers,
                data={"attempt_id": attempt_id, "result_json": json.dumps(payload)},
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
                        "attempt_id": attempt_id,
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
    except StaleRunPodAttempt:
        logger.info("Stopping stale RunPod attempt %s for job %s", attempt_id, job_id)
        return {"status": "stale_attempt", "job_id": job_id}
    except Exception as exc:
        logger.exception("RunPod bridge execution failed for job %s", job_id)
        if completion_started:
            response = exc.response if isinstance(exc, requests.HTTPError) else None
            detail = ""
            if response is not None:
                try:
                    detail = str(response.json().get("detail", ""))
                except (AttributeError, TypeError, ValueError):
                    detail = ""
            if response is not None and response.status_code == 409:
                if detail == "stale_attempt":
                    return {"status": "stale_attempt", "job_id": job_id}
                if detail.startswith("job_"):
                    state = detail.removeprefix("job_")
                    return {"status": state, "job_id": job_id}
            if response is not None and 400 <= response.status_code < 500:
                # A bounded client error is a definite rejection: the bridge
                # did not accept the artifact, so finalize this attempt as a
                # failure instead of leaving it processing until lease expiry.
                completion_started = False
            else:
                # A timeout, lost response, parse error or server failure may
                # follow a committed completion. Do not turn that ambiguous
                # success into a failure.
                return {
                    "status": "unknown",
                    "error": "bridge_completion_unconfirmed",
                    "job_id": job_id,
                }
        if claimed:
            try:
                requests.post(
                    f"{base}/fail", headers=headers,
                    data={"attempt_id": attempt_id, "error": type(exc).__name__}, timeout=30,
                ).raise_for_status()
            except Exception:
                logger.exception("Unable to report RunPod bridge failure for job %s", job_id)
        return {"status": "error", "error": "bridge_execution_failed", "job_id": job_id}


def start_serverless() -> None:
    import runpod

    runpod.serverless.start({"handler": handle})


if __name__ == "__main__":
    start_serverless()
