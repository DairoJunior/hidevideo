"""Export endpoints: stream and download perturbed video."""

import logging
import re
import subprocess
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse

from backend.auth.dependencies import get_current_user
from backend.auth.models import User
from backend.core.ffmpeg_path import get_ffmpeg
from backend.core.job_manager import job_manager
from backend.storage.file_store import file_store

logger = logging.getLogger(__name__)

router = APIRouter()


def build_export_filename(
    original_name: str,
    hide_mode: str,
    resolution: Optional[str] = None,
    variation_index: Optional[int] = None,
) -> str:
    """Build a stable download name that identifies the processing module."""
    match = re.fullmatch(r"hide_(video|image)_(\d+)", str(hide_mode or ""))
    module_slug = (
        f"h{'v' if match.group(1) == 'video' else 'i'}{match.group(2)}"
        if match
        else str(hide_mode or "media-tools").replace("_", "-")
    )
    variation = f"-var{variation_index:02d}" if variation_index is not None else ""
    suffix = f"-{resolution}" if resolution else ""
    extension = ".png" if match and match.group(1) == "image" else ".mp4"
    return f"approved_{original_name}-{module_slug}{variation}{suffix}{extension}"


def _cleanup_after_download(job_id: str, video_id: str):
    """Delete the original upload and the processed job after a download.

    Runs as a Starlette BackgroundTask, i.e. only AFTER the file response
    has been fully sent to the client, so the download is never truncated.
    """
    try:
        job_manager.delete_job(job_id)
    except Exception as e:
        logger.warning(f"Cleanup: failed to delete job {job_id}: {e}")
    try:
        file_store.delete_file(video_id)
    except Exception as e:
        logger.warning(f"Cleanup: failed to delete upload {video_id}: {e}")
    logger.info(f"Auto-cleanup done for job {job_id} / video {video_id}")

# Valid export resolutions: WxH
_VALID_RESOLUTIONS = {
    "640x640", "1080x1080",
    "640x800", "1080x1350",
    "854x480", "1280x720", "1920x1080",
    "480x854", "720x1280", "1080x1920",
}


def _job_is_image(job) -> bool:
    """True if the job produced a still image instead of a video."""
    return bool(job.results and job.results.get("is_image"))


def _get_completed_job(job_id: str, user: User):
    """Get a completed job (owned by ``user``) or raise HTTP error.

    Ownership is enforced first: a job owned by another user is reported as
    404, identical to a missing job, so ids cannot be probed (IDOR).

    The returned output path is the image PNG for image jobs, or the video MP4
    otherwise.
    """
    job = job_manager.get_job(job_id)
    if not job or (not user.is_admin and job.owner_id != user.id):
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    if job.status.value != "completed":
        raise HTTPException(
            status_code=400,
            detail=f"Job {job_id} is {job.status.value}, not completed",
        )

    output_path = job.output_image_path if _job_is_image(job) else job.output_video_path
    if not output_path.exists() and job.result_object_key:
        try:
            from backend.storage.object_store import ObjectStore
            ObjectStore.from_environment().download_file(job.result_object_key, output_path)
        except Exception as exc:
            logger.warning("Unable to restore private result %s: %s", job_id, exc)
    if not output_path.exists():
        raise HTTPException(status_code=404, detail="Output file not found")

    return job, output_path


def _rescale_video(input_path: Path, resolution: str, job_id: str) -> Path:
    """Re-encode video to a specific resolution. Caches result."""
    w, h = resolution.split("x")
    cache_name = f"{job_id}_{w}x{h}.mp4"
    cache_path = input_path.parent / cache_name

    if cache_path.exists():
        return cache_path

    try:
        cmd = [
            get_ffmpeg(),
            "-i", str(input_path),
            "-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2",
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "20",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-movflags", "+faststart",
            "-y", str(cache_path),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if result.returncode != 0:
            logger.error(f"Rescale failed: {result.stderr[:500]}")
            raise HTTPException(status_code=500, detail="Erro ao redimensionar video")
        logger.info(f"Rescaled video to {resolution}: {cache_path}")
        return cache_path
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=500, detail="Timeout ao redimensionar video")


@router.get("/api/export/{job_id}")
async def export_video(
    job_id: str,
    resolution: Optional[str] = Query(default=None),
    user: User = Depends(get_current_user),
):
    """Download the perturbed output video (Content-Disposition: attachment).

    Optional query param: resolution=WxH (e.g. 1080x1920 for Reels Full HD).
    """
    job, output_path = _get_completed_job(job_id, user)

    # Build filename from original upload name
    original_name = "video"
    file_info = file_store.get_file(job.video_id)
    if file_info and file_info.get("filename"):
        stem = Path(file_info["filename"]).stem
        original_name = stem

    # Image jobs: return the PNG directly (no rescale / ffmpeg for images).
    if _job_is_image(job):
        return FileResponse(
            path=str(output_path),
            media_type="image/png",
            filename=build_export_filename(original_name, job.config.get("hide_mode", "hide_image_1")),
        )

    # Rescale if resolution requested
    if resolution and resolution != "original":
        if resolution not in _VALID_RESOLUTIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Resolucao invalida: {resolution}. Validas: {sorted(_VALID_RESOLUTIONS)}",
            )
        output_path = _rescale_video(output_path, resolution, job_id)
        filename = build_export_filename(original_name, job.config.get("hide_mode"), resolution)
    else:
        filename = build_export_filename(original_name, job.config.get("hide_mode"))

    return FileResponse(
        path=str(output_path),
        media_type="video/mp4",
        filename=filename,
    )


@router.get("/api/stream/{job_id}")
async def stream_video(job_id: str, user: User = Depends(get_current_user)):
    """Stream the perturbed output for inline preview (no download header).

    Serves a PNG for image jobs and an MP4 for video jobs.
    """
    job, output_path = _get_completed_job(job_id, user)

    media_type = "image/png" if _job_is_image(job) else "video/mp4"
    return FileResponse(
        path=str(output_path),
        media_type=media_type,
    )


@router.get("/api/video/original/{video_id}")
async def stream_original_video(
    video_id: str, user: User = Depends(get_current_user)
):
    """Stream the original uploaded video for inline playback."""
    file_info = file_store.get_file(video_id)
    if not file_info:
        raise HTTPException(status_code=404, detail=f"Video {video_id} not found")
    # Per-user access: only the uploader (or an admin) may stream it.
    if not user.is_admin and file_info.get("owner_id") != user.id:
        raise HTTPException(status_code=404, detail=f"Video {video_id} not found")

    file_path = Path(file_info["path"])
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Original file not found")

    # Serve images with an image media type so <img> previews work; default to
    # video/mp4 for everything else.
    _img_media = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
    media_type = _img_media.get(file_path.suffix.lower(), "video/mp4")
    return FileResponse(
        path=str(file_path),
        media_type=media_type,
    )


def _completed_variation(job, artifact_id: str):
    variations = (job.results or {}).get("variations", [])
    return next((
        item for item in variations
        if item.get("artifact_id") == artifact_id and item.get("state") == "completed"
    ), None)


def _resolve_secondary_artifact(job, artifact_id: str) -> tuple:
    artifact = job_manager.get_artifact(job.job_id, artifact_id)
    if artifact is None or artifact.state != "available":
        raise HTTPException(status_code=404, detail="Artifact not found")
    if not artifact.relative_path:
        raise HTTPException(status_code=404, detail="Artifact not available locally")
    root = job.job_dir.resolve()
    path = (root / artifact.relative_path).resolve()
    if path != root and root not in path.parents:
        raise HTTPException(status_code=404, detail="Artifact not found")
    if not path.is_file() and artifact.object_key:
        try:
            from backend.storage.object_store import ObjectStore
            path.parent.mkdir(parents=True, exist_ok=True)
            ObjectStore.from_environment().download_file(artifact.object_key, path)
        except Exception as exc:
            logger.warning("Unable to restore private secondary artifact %s: %s", artifact_id, exc)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Artifact file not found")
    return artifact, path


@router.get("/api/export/{job_id}/variations/{artifact_id}")
async def export_variation(
    job_id: str,
    artifact_id: str,
    user: User = Depends(get_current_user),
):
    job, _base_path = _get_completed_job(job_id, user)
    if not re.fullmatch(r"var0[1-5]", artifact_id):
        raise HTTPException(status_code=404, detail="Variation not found")
    manifest_item = _completed_variation(job, artifact_id)
    if manifest_item is None:
        raise HTTPException(status_code=404, detail="Variation not found")
    artifact, path = _resolve_secondary_artifact(job, artifact_id)
    return FileResponse(
        path=str(path),
        media_type="video/mp4",
        filename=manifest_item.get("filename") or artifact.filename,
    )


@router.get("/api/export/{job_id}/variations.zip")
async def export_variations_zip(
    job_id: str,
    user: User = Depends(get_current_user),
):
    job, _base_path = _get_completed_job(job_id, user)
    if (job.results or {}).get("variation_summary", {}).get("bundle_state") != "completed":
        raise HTTPException(status_code=404, detail="Variation bundle not found")
    artifact, path = _resolve_secondary_artifact(job, "bundle")
    return FileResponse(
        path=str(path),
        media_type="application/zip",
        filename=artifact.filename,
    )
