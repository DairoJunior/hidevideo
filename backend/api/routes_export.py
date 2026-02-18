"""Export endpoints: stream and download perturbed video."""

from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from backend.core.job_manager import job_manager
from backend.storage.file_store import file_store

router = APIRouter()


def _get_completed_job(job_id: str):
    """Get a completed job or raise HTTP error."""
    job = job_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    if job.status.value != "completed":
        raise HTTPException(
            status_code=400,
            detail=f"Job {job_id} is {job.status.value}, not completed",
        )

    output_path = job.output_video_path
    if not output_path.exists():
        raise HTTPException(status_code=404, detail="Output video file not found")

    return job, output_path


@router.get("/api/export/{job_id}")
async def export_video(job_id: str):
    """Download the perturbed output video (Content-Disposition: attachment)."""
    job, output_path = _get_completed_job(job_id)

    # Build filename from original upload name
    original_name = "video"
    file_info = file_store.get_file(job.video_id)
    if file_info and file_info.get("filename"):
        stem = Path(file_info["filename"]).stem
        original_name = stem

    return FileResponse(
        path=str(output_path),
        media_type="video/mp4",
        filename=f"approved_{original_name}.mp4",
    )


@router.get("/api/stream/{job_id}")
async def stream_video(job_id: str):
    """Stream the perturbed video for inline playback (no download header)."""
    _, output_path = _get_completed_job(job_id)

    return FileResponse(
        path=str(output_path),
        media_type="video/mp4",
    )


@router.get("/api/video/original/{video_id}")
async def stream_original_video(video_id: str):
    """Stream the original uploaded video for inline playback."""
    file_info = file_store.get_file(video_id)
    if not file_info:
        raise HTTPException(status_code=404, detail=f"Video {video_id} not found")

    file_path = Path(file_info["path"])
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Original video file not found")

    return FileResponse(
        path=str(file_path),
        media_type="video/mp4",
    )
