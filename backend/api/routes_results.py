"""Results endpoint: fetch job results and status."""

from fastapi import APIRouter, HTTPException

from backend.core.job_manager import job_manager

router = APIRouter()


@router.get("/api/status/{job_id}")
async def get_job_status(job_id: str):
    """Get current job status and progress."""
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    return {
        "job_id": job.job_id,
        "status": job.status.value,
        "progress": {
            "percent": job.progress.percent,
            "stage": job.progress.stage,
            "frame_current": job.progress.frame_current,
            "frame_total": job.progress.frame_total,
            "message": job.progress.message,
        },
        "error": job.error,
    }


@router.get("/api/results/{job_id}")
async def get_job_results(job_id: str):
    """Get full job results (after completion)."""
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    if job.status.value == "processing":
        return {
            "job_id": job.job_id,
            "status": "processing",
            "progress": {
                "percent": job.progress.percent,
                "stage": job.progress.stage,
            },
        }

    if job.status.value == "failed":
        return {
            "job_id": job.job_id,
            "status": "failed",
            "error": job.error,
        }

    return {
        "job_id": job.job_id,
        "status": job.status.value,
        "results": job.results,
    }
