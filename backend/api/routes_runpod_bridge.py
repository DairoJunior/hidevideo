"""Signed, private bridge used by RunPod workers and Contabo storage."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse

from backend.core.job_manager import JobStatus, job_manager
from backend.runpod.bridge import verify_claim
from backend.storage.file_store import file_store

router = APIRouter(prefix="/api/internal/runpod", tags=["runpod-bridge"])


def _claim(job_id: str, token: Optional[str]):
    secret = os.environ.get("RUNPOD_BRIDGE_SIGNING_SECRET", "").strip()
    claim = verify_claim(secret, token or "", job_id) if secret else None
    if not claim:
        raise HTTPException(status_code=401, detail="invalid_bridge_token")
    return claim


@router.get("/jobs/{job_id}")
def claim_job(job_id: str, x_hidevideo_bridge_token: Optional[str] = Header(default=None)):
    claim = _claim(job_id, x_hidevideo_bridge_token)
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job_not_found")
    if job.status not in {JobStatus.PENDING, JobStatus.PROCESSING}:
        raise HTTPException(status_code=409, detail=f"job_{job.status.value}")
    if job.status == JobStatus.PENDING:
        job.status = JobStatus.PROCESSING
        job_manager.repository.save(job)
    return {
        "job_id": job.job_id,
        "video_id": job.video_id,
        "owner_id": job.owner_id,
        "config": job.config,
        "worker_class": claim["worker_class"],
    }


@router.get("/jobs/{job_id}/input")
def download_input(job_id: str, x_hidevideo_bridge_token: Optional[str] = Header(default=None)):
    _claim(job_id, x_hidevideo_bridge_token)
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job_not_found")
    path = file_store.get_path(job.video_id)
    if not path or not Path(path).is_file():
        raise HTTPException(status_code=404, detail="input_not_found")
    return FileResponse(path, media_type="application/octet-stream")


@router.post("/jobs/{job_id}/complete")
def complete_job(
    job_id: str,
    output: UploadFile = File(...),
    result_json: str = "{}",
    x_hidevideo_bridge_token: Optional[str] = Header(default=None),
):
    _claim(job_id, x_hidevideo_bridge_token)
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job_not_found")
    if job.status not in {JobStatus.PENDING, JobStatus.PROCESSING}:
        raise HTTPException(status_code=409, detail=f"job_{job.status.value}")
    try:
        payload = json.loads(result_json or "{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="invalid_result") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="invalid_result")
    if payload.get("terminal_state") == "blocked":
        job.status = JobStatus.BLOCKED
        job.results = {k: v for k, v in payload.items() if k != "output_path"}
        job_manager.repository.save(job)
        return {"status": "blocked", "job_id": job_id}

    destination = (
        job.output_image_path
        if job.config.get("hide_mode", "").startswith("hide_image")
        else job.output_video_path
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("wb") as target:
        shutil.copyfileobj(output.file, target)
    payload.pop("output_path", None)
    job.results = payload
    job.status = JobStatus.COMPLETED
    job_manager.repository.save(job)
    return {"status": "completed", "job_id": job_id}
