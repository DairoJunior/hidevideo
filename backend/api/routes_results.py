"""Results endpoint: fetch job results and status."""

from fastapi import APIRouter, Depends, HTTPException

from backend.auth.dependencies import get_current_user
from backend.auth.labels import progress_for_user, sanitize_for_user
from backend.auth.models import User
from backend.core.job_manager import Job, job_manager

router = APIRouter()


def _visible_error(job: Job, user: User):
    """Return the failure reason with real names masked for regular users.

    ``job.error`` is written by the pipeline and routinely names the thing that
    failed: a real one reads ``model_artifact_missing:yolov8n.pt``. Every other
    field a user can see goes through ``labels.py`` first, so this one has to as
    well — otherwise a failed job is all it takes to learn the model names.
    ``sanitize_for_user`` returns None unchanged, and leaves an admin's copy
    untouched.
    """
    return sanitize_for_user(job.error, user)


def _get_owned_job(job_id: str, user: User) -> Job:
    """Fetch a job and enforce per-user ownership.

    Returns the job only if it exists AND belongs to ``user`` (or ``user`` is
    an admin). Otherwise raises 404 — the same status whether the job is
    missing or owned by someone else, so IDs cannot be probed.
    """
    job = job_manager.get_job(job_id)
    if not job or (not user.is_admin and job.owner_id != user.id):
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")
    return job


@router.get("/api/status/{job_id}")
async def get_job_status(job_id: str, user: User = Depends(get_current_user)):
    """Get current job status and progress."""
    job = _get_owned_job(job_id, user)
    visible_progress = progress_for_user(
        percent=job.progress.percent,
        stage=job.progress.stage,
        message=job.progress.message,
        user=user,
    )

    return {
        "job_id": job.job_id,
        "status": job.status.value,
        "progress": {
            "percent": job.progress.percent,
            "stage": visible_progress["stage"],
            "frame_current": job.progress.frame_current,
            "frame_total": job.progress.frame_total,
            "message": visible_progress["message"],
        },
        "error": _visible_error(job, user),
    }


@router.get("/api/results/{job_id}")
async def get_job_results(job_id: str, user: User = Depends(get_current_user)):
    """Get full job results (after completion).

    For non-admin users, real model/technology names in the results are
    replaced with generic labels on the server before serialization, so the
    real names never reach the client.
    """
    job = _get_owned_job(job_id, user)

    if job.status.value == "processing":
        visible_progress = progress_for_user(
            percent=job.progress.percent,
            stage=job.progress.stage,
            message=job.progress.message,
            user=user,
        )
        return {
            "job_id": job.job_id,
            "status": "processing",
            "progress": {
                "percent": job.progress.percent,
                "stage": visible_progress["stage"],
            },
        }

    if job.status.value == "failed":
        return {
            "job_id": job.job_id,
            "status": "failed",
            "error": _visible_error(job, user),
        }

    return {
        "job_id": job.job_id,
        "status": job.status.value,
        "results": sanitize_for_user(job.results, user),
    }
