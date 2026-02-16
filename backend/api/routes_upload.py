"""Upload endpoint."""

from fastapi import APIRouter, File, UploadFile, HTTPException

from backend.config import MAX_VIDEO_SIZE_MB, SUPPORTED_FORMATS
from backend.core.video_io import get_video_info
from backend.storage.file_store import file_store

router = APIRouter()


@router.post("/api/upload")
async def upload_video(file: UploadFile = File(...)):
    """Upload a video file.

    Returns video_id and metadata.
    """
    # Validate file extension
    ext = "." + file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext not in SUPPORTED_FORMATS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported format '{ext}'. Supported: {SUPPORTED_FORMATS}",
        )

    # Read file content
    content = await file.read()
    size_mb = len(content) / (1024 * 1024)

    if size_mb > MAX_VIDEO_SIZE_MB:
        raise HTTPException(
            status_code=400,
            detail=f"File too large ({size_mb:.1f} MB). Max: {MAX_VIDEO_SIZE_MB} MB",
        )

    # Save file
    metadata = file_store.save_upload(file.filename, content)

    # Get video info
    try:
        video_info = get_video_info(metadata["path"])
        metadata["video_info"] = video_info
    except Exception as e:
        file_store.delete_file(metadata["video_id"])
        raise HTTPException(status_code=400, detail=f"Invalid video file: {e}")

    return metadata
