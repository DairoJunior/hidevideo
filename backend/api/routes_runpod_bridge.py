"""Signed, private bridge used by RunPod workers and Contabo storage."""

from __future__ import annotations

import json
import hashlib
import math
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StrictInt, field_validator

from backend.core.job_manager import JobStatus, job_manager
from backend.models.capability_catalog import CAPABILITIES
from backend.runpod.bridge import verify_claim
from backend.storage.file_store import file_store

router = APIRouter(prefix="/api/internal/runpod", tags=["runpod-bridge"])


class RunPodProgressPayload(BaseModel):
    attempt_id: UUID
    progress: float = Field(ge=0, le=99)
    stage: str = Field(default="", max_length=128)
    message: str = Field(default="", max_length=256)
    frame_current: StrictInt = Field(default=0, ge=0)
    frame_total: StrictInt = Field(default=0, ge=0)

    @field_validator("progress", mode="before")
    @classmethod
    def validate_finite_progress(cls, value):
        if isinstance(value, bool):
            raise ValueError("progress must be a finite number")
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("progress must be a finite number") from exc
        if not math.isfinite(number):
            raise ValueError("progress must be a finite number")
        return number


def _valid_face_validation_result(result: object) -> bool:
    if not isinstance(result, dict):
        return False
    status = result.get("status")
    if status in {"skipped", "failed"}:
        reason = result.get("reason")
        return (
            result.get("model_id") == CAPABILITIES["face_validator"].model_id
            and isinstance(reason, str)
            and bool(reason)
            and not (status == "skipped" and reason == "not_requested")
        )
    if status != "completed":
        return False
    sampled_frames = result.get("sampled_frames")
    source_faces = result.get("source_faces")
    output_faces = result.get("output_faces")
    comparable_faces = result.get("comparable_faces")
    counts = (sampled_frames, source_faces, output_faces, comparable_faces)
    similarity = result.get("mean_cosine_similarity")
    if (
        result.get("model_id") != CAPABILITIES["face_validator"].model_id
        or not all(
            isinstance(value, int) and not isinstance(value, bool) and value >= 0
            for value in counts
        )
        or sampled_frames <= 0
    ):
        return False

    outcome = result.get("comparison_outcome")
    if outcome == "no_comparable_faces":
        return comparable_faces == 0 and similarity is None
    if outcome != "measured" or not (
        0 < comparable_faces <= sampled_frames
        and comparable_faces <= source_faces
        and comparable_faces <= output_faces
    ):
        return False
    return (
        isinstance(similarity, (int, float))
        and not isinstance(similarity, bool)
        and -1.0 <= similarity <= 1.0
        and math.isfinite(float(similarity))
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _claim(job_id: str, token: Optional[str]):
    secret = os.environ.get("RUNPOD_BRIDGE_SIGNING_SECRET", "").strip()
    claim = verify_claim(secret, token or "", job_id) if secret else None
    if not claim:
        raise HTTPException(status_code=401, detail="invalid_bridge_token")
    return claim


def _require_current_attempt(job, claim) -> None:
    if str(job.runpod_attempt_id or "") != str(claim["attempt_id"]):
        raise HTTPException(status_code=409, detail="stale_attempt")


@router.post("/jobs/{job_id}/progress")
def update_job_progress(
    job_id: str,
    payload: RunPodProgressPayload,
    x_hidevideo_bridge_token: Optional[str] = Header(default=None),
):
    claim = _claim(job_id, x_hidevideo_bridge_token)
    attempt_id = str(payload.attempt_id)
    if attempt_id != claim["attempt_id"]:
        raise HTTPException(status_code=409, detail="stale_attempt")
    percent = int(payload.progress)
    outcome = job_manager.repository.update_bridge_progress(
        job_id,
        attempt_id,
        percent=percent,
        stage=payload.stage,
        frame_current=payload.frame_current,
        frame_total=payload.frame_total,
        message=payload.message,
    )
    if outcome is None:
        raise HTTPException(status_code=404, detail="job_not_found")
    if outcome == "stale_attempt":
        raise HTTPException(status_code=409, detail="stale_attempt")
    if outcome == "progress_regression":
        raise HTTPException(status_code=409, detail="progress_regression")
    if outcome != "updated":
        raise HTTPException(status_code=409, detail=f"job_{outcome}")
    return {"status": "processing", "progress": percent}


@router.get("/jobs/{job_id}")
def claim_job(job_id: str, x_hidevideo_bridge_token: Optional[str] = Header(default=None)):
    claim = _claim(job_id, x_hidevideo_bridge_token)
    job, won_claim = job_manager.repository.claim_bridge_job(
        job_id, claim["worker_class"],
        attempt_id=claim["attempt_id"],
        lease_expires_at=datetime.fromtimestamp(claim["exp"], timezone.utc),
    )
    if not job:
        raise HTTPException(status_code=404, detail="job_not_found")
    if not won_claim:
        _require_current_attempt(job, claim)
        raise HTTPException(status_code=409, detail=f"job_{job.status.value}")
    return {
        "job_id": job.job_id,
        "video_id": job.video_id,
        "owner_id": job.owner_id,
        "config": job.config,
        "worker_class": claim["worker_class"],
        "attempt_id": claim["attempt_id"],
    }


@router.get("/jobs/{job_id}/input")
def download_input(job_id: str, x_hidevideo_bridge_token: Optional[str] = Header(default=None)):
    claim = _claim(job_id, x_hidevideo_bridge_token)
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job_not_found")
    _require_current_attempt(job, claim)
    if job.status != JobStatus.PROCESSING:
        raise HTTPException(status_code=409, detail=f"job_{job.status.value}")
    path = file_store.get_path(job.video_id)
    if not path or not Path(path).is_file():
        raise HTTPException(status_code=404, detail="input_not_found")
    return FileResponse(path, media_type="application/octet-stream")


@router.get("/jobs/{job_id}/audio")
def download_hv7_audio(job_id: str, x_hidevideo_bridge_token: Optional[str] = Header(default=None)):
    claim = _claim(job_id, x_hidevideo_bridge_token)
    job = job_manager.get_job(job_id)
    if not job or job.config.get("hide_mode") != "hide_video_7":
        raise HTTPException(status_code=404, detail="audio_not_found")
    _require_current_attempt(job, claim)
    if job.status != JobStatus.PROCESSING:
        raise HTTPException(status_code=409, detail=f"job_{job.status.value}")
    upload_id = str(job.config.get("hv7_audio_upload_id") or "")
    record = file_store.get_file(upload_id)
    path = Path(str(record.get("path", ""))) if record else None
    if (
        not record or not path or not path.is_file()
        or record.get("owner_id") != job.owner_id
        or record.get("kind") != "audio"
        or Path(str(record.get("filename", ""))).suffix.lower() != ".mp3"
        or record.get("state", "available") != "available"
    ):
        raise HTTPException(status_code=404, detail="audio_not_found")
    return FileResponse(path, media_type="audio/mpeg")


@router.post("/jobs/{job_id}/complete")
def complete_job(
    job_id: str,
    output: UploadFile = File(...),
    result_json: str = Form("{}"),
    artifact_manifest_json: str = Form("[]"),
    artifacts: list[UploadFile] = File(default=[]),
    x_hidevideo_bridge_token: Optional[str] = Header(default=None),
):
    claim = _claim(job_id, x_hidevideo_bridge_token)
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job_not_found")
    try:
        payload = json.loads(result_json or "{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="invalid_result") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="invalid_result")
    try:
        artifact_manifest = json.loads(artifact_manifest_json or "[]")
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="invalid_artifact_manifest") from exc
    if not isinstance(artifact_manifest, list) or len(artifact_manifest) != len(artifacts):
        raise HTTPException(status_code=400, detail="invalid_artifact_manifest")
    if payload.get("terminal_state") == "blocked":
        state = job_manager.repository.finalize_bridge_job(
            job_id, JobStatus.BLOCKED,
            attempt_id=claim["attempt_id"],
            payload={
                k: v for k, v in payload.items()
                if k not in {"output_path", "output_image", "output_video", "artifacts"}
            },
        )
        if state is None:
            raise HTTPException(status_code=404, detail="job_not_found")
        if state == "stale_attempt":
            raise HTTPException(status_code=409, detail="stale_attempt")
        return {"status": state, "job_id": job_id}

    validation_requested = bool(
        job.config.get("face_attack") or job.config.get("face_validation")
    )
    model_validation = payload.get("model_validation")
    face_validation = (
        model_validation.get("face_validator", {})
        if isinstance(model_validation, dict)
        else {}
    )
    if (
        validation_requested
        and not _valid_face_validation_result(face_validation)
    ):
        reason = "worker_result_missing" if not face_validation else "invalid_worker_result"
        payload["model_validation"] = {
            **(model_validation if isinstance(model_validation, dict) else {}),
            "face_validator": {
                "status": "failed",
                "reason": reason,
            },
        }

    descriptors = []
    seen = set()
    for descriptor, upload in zip(artifact_manifest, artifacts):
        artifact_id = str(descriptor.get("artifact_id", "")) if isinstance(descriptor, dict) else ""
        if artifact_id == "bundle":
            relative_path = "variations.zip"
            kind = "zip"
        elif re.fullmatch(r"var0[1-5]", artifact_id):
            relative_path = f"variations/{artifact_id}.mp4"
            kind = "variation"
        else:
            raise HTTPException(status_code=400, detail="invalid_artifact_manifest")
        if artifact_id in seen:
            raise HTTPException(status_code=400, detail="invalid_artifact_manifest")
        seen.add(artifact_id)
        descriptors.append((upload, {
            "artifact_id": artifact_id,
            "kind": kind,
            "filename": Path(str(descriptor.get("filename") or Path(relative_path).name)).name,
            "relative_path": relative_path,
            "state": "available",
        }))
    payload.pop("output_path", None)
    payload.pop("output_image", None)
    payload.pop("output_video", None)
    payload.pop("artifacts", None)
    # Copy and hash potentially large uploads before taking the database lock.
    # Only the winning callback may rename staged files into published paths.
    with TemporaryDirectory(prefix=".bridge-", dir=job.job_dir) as directory:
        staging = Path(directory)
        base = staging / "output"
        with base.open("wb") as target:
            shutil.copyfileobj(output.file, target)
        records = []
        for upload, record in descriptors:
            path = staging / record["artifact_id"]
            with path.open("wb") as target:
                shutil.copyfileobj(upload.file, target)
            records.append({**record, "byte_size": path.stat().st_size, "checksum": _sha256(path)})

        def publish(locked_job):
            destination = (locked_job.output_image_path
                           if locked_job.config.get("hide_mode", "").startswith("hide_image")
                           else locked_job.output_video_path)
            base.replace(destination)
            for record in records:
                destination = locked_job.job_dir / record["relative_path"]
                destination.parent.mkdir(parents=True, exist_ok=True)
                (staging / record["artifact_id"]).replace(destination)
            return records

        state = job_manager.repository.finalize_bridge_job(
            job_id, JobStatus.COMPLETED, attempt_id=claim["attempt_id"],
            payload=payload, publish=publish,
        )
    if state is None:
        raise HTTPException(status_code=404, detail="job_not_found")
    if state == "stale_attempt":
        raise HTTPException(status_code=409, detail="stale_attempt")
    return {"status": state, "job_id": job_id}


@router.post("/jobs/{job_id}/fail")
def fail_job(
    job_id: str,
    error: str = Form("bridge_execution_failed"),
    x_hidevideo_bridge_token: Optional[str] = Header(default=None),
):
    claim = _claim(job_id, x_hidevideo_bridge_token)
    state = job_manager.repository.finalize_bridge_job(
        job_id, JobStatus.FAILED, attempt_id=claim["attempt_id"],
        error=str(error or "bridge_execution_failed")[:500],
    )
    if state is None:
        raise HTTPException(status_code=404, detail="job_not_found")
    if state == "stale_attempt":
        raise HTTPException(status_code=409, detail="stale_attempt")
    return {"status": state, "job_id": job_id}
