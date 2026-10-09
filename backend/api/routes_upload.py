"""Upload endpoint."""

import asyncio
import logging
import subprocess
from pathlib import Path

from fastapi import APIRouter, Depends, File, UploadFile, HTTPException, Query, Request
from pydantic import BaseModel, Field

from backend.auth.dependencies import get_current_user
from backend.auth.models import User
from backend.config import (
    JOB_RETENTION_SEC,
    MAX_IMAGE_SIZE_MB,
    MAX_TOTAL_STORAGE_MB,
    MAX_VIDEO_SIZE_MB,
    SUPPORTED_FORMATS,
    SUPPORTED_AUDIO_FORMATS,
    UPLOAD_DIR,
)
from backend.core.ffmpeg_path import get_ffmpeg
from backend.core.job_manager import JobStatus, job_manager
from backend.core.magic_bytes import is_valid_signature
from backend.core.image_safety import validate_image_bytes, validate_image_file
from backend.core.video_io import get_video_info, has_audio_stream, validate_video_facts
from backend.core.audio_media_io import validate_audio_facts
from backend.storage.file_store import file_store
from backend.storage.resumable_upload import OffsetConflict, ResumableUploadService

logger = logging.getLogger(__name__)

router = APIRouter()

_UPLOAD_CHUNK_SIZE = 1024 * 1024
_RESUMABLE_CHUNK_SIZE = 8 * 1024 * 1024
# Compression is CPU/disk intensive; serialize FFmpeg jobs so concurrent
# requests do not exhaust resources or make the browser lose the connection.
_compress_semaphore = asyncio.Semaphore(1)


class StartUploadRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=512)
    size: int = Field(gt=0, le=MAX_VIDEO_SIZE_MB * 1024 * 1024)
    media_type: str = Field(default="application/octet-stream", max_length=128)


def _resumable_service():
    return ResumableUploadService(file_store.repository, UPLOAD_DIR, _RESUMABLE_CHUNK_SIZE)


def _owned_or_404(service, upload_id, owner_id):
    try:
        row = service.status(upload_id, owner_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="ID de upload invalido")
    if not row:
        raise HTTPException(status_code=404, detail="Upload nao encontrado")
    return row


@router.post("/api/uploads/start")
async def start_resumable_upload(payload: StartUploadRequest, user: User = Depends(get_current_user)):
    ext = Path(payload.filename).suffix.lower()
    is_image = ext in {".jpg", ".jpeg", ".png"}
    is_audio = ext in SUPPORTED_AUDIO_FORMATS
    if not is_image and not is_audio and ext not in SUPPORTED_FORMATS:
        raise HTTPException(status_code=400, detail="Formato de arquivo nao suportado")
    try:
        row = _resumable_service().start(
            user.id, payload.filename, payload.size, payload.media_type,
            kind="image" if is_image else "audio" if is_audio else "video",
        )
        return {"upload_id": row["upload_id"], "chunk_size": row["chunk_size"], "committed_offset": 0}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _upload_status_payload(row):
    return {
        "upload_id": row["upload_id"],
        "filename": row["filename"],
        "kind": row["kind"],
        "size": row["size"],
        "committed_offset": row["received_size"],
        "expected_size": row["expected_size"],
        "state": row["state"],
        "media_info": row["video_info"] or {},
    }


@router.get("/api/uploads/latest")
async def latest_available_upload(user: User = Depends(get_current_user)):
    row = file_store.repository.latest_available(user.id)
    if not row:
        raise HTTPException(status_code=404, detail="Nenhum upload recente")
    return _upload_status_payload(row)


@router.get("/api/uploads/{upload_id}")
async def resumable_upload_status(upload_id: str, user: User = Depends(get_current_user)):
    row = _owned_or_404(_resumable_service(), upload_id, user.id)
    return _upload_status_payload(row)


@router.put("/api/uploads/{upload_id}/chunk")
async def append_resumable_chunk(
    upload_id: str, request: Request, offset: int = Query(ge=0),
    user: User = Depends(get_current_user),
):
    service = _resumable_service()
    _owned_or_404(service, upload_id, user.id)
    try:
        row = await service.append(upload_id, user.id, offset, request)
        return {"upload_id": upload_id, "committed_offset": row["received_size"]}
    except OffsetConflict as exc:
        raise HTTPException(status_code=409, detail={"message": "Offset divergente", "committed_offset": exc.committed_offset})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/uploads/{upload_id}/complete")
async def complete_resumable_upload(upload_id: str, user: User = Depends(get_current_user)):
    service = _resumable_service()
    row = _owned_or_404(service, upload_id, user.id)
    try:
        metadata = service.complete(upload_id, user.id)
        path = Path(metadata["path"])
        with path.open("rb") as source:
            signature = source.read(32)
        ext = path.suffix.lower()
        kind = row["kind"]
        if not is_valid_signature(ext, signature, kind):
            service.abort(upload_id, user.id)
            raise HTTPException(status_code=400, detail="Conteudo do arquivo invalido")
        if kind == "video":
            facts = validate_video_facts(get_video_info(str(path)))
            # HV7 needs an explicit audio capability signal so the frontend
            # can disable the module before the API returns a 400.
            facts["has_audio"] = has_audio_stream(str(path))
            metadata["video_info"] = facts
        elif kind == "image":
            validate_image_file(path)
            import cv2
            image = cv2.imread(str(path))
            if image is None:
                raise ValueError("Imagem invalida")
            facts = {"width": image.shape[1], "height": image.shape[0]}
            metadata["image_info"] = facts
            metadata["is_image"] = True
        else:
            facts = validate_audio_facts(path)
            metadata["audio_info"] = facts
            metadata["is_audio"] = True
        file_store.update_media_facts(upload_id, facts)
        shared = file_store.publish_shared(upload_id)
        if shared:
            metadata["object_key"] = shared.get("object_key")
            metadata["storage_backend"] = shared.get("storage_backend")
        return metadata
    except HTTPException:
        raise
    except OffsetConflict as exc:
        raise HTTPException(status_code=409, detail={"message": "Upload incompleto", "committed_offset": exc.committed_offset})
    except Exception as exc:
        try:
            service.abort(upload_id, user.id)
        except Exception:
            pass
        raise HTTPException(status_code=400, detail=f"Arquivo invalido: {exc}")


@router.delete("/api/uploads/{upload_id}")
async def abort_resumable_upload(upload_id: str, user: User = Depends(get_current_user)):
    service = _resumable_service()
    row = _owned_or_404(service, upload_id, user.id)
    upload_id = row["upload_id"]
    jobs = job_manager.list_jobs()
    related_jobs = [job for job in jobs if job.video_id == upload_id]
    referenced_jobs = [
        job for job in jobs
        if job.video_id == upload_id
        or (getattr(job, "config", {}) or {}).get("hv7_audio_upload_id") == upload_id
    ]
    if any(job.status in {JobStatus.PENDING, JobStatus.PROCESSING} for job in referenced_jobs):
        raise HTTPException(
            status_code=409,
            detail="Este arquivo esta sendo processado e nao pode ser removido agora",
        )

    if row["state"] == "available":
        for job in related_jobs:
            job_manager.delete_job(job.job_id)
        file_store.delete_file(upload_id)
    else:
        service.abort(upload_id, user.id)
    return {"ok": True}


async def _save_upload_streaming(
    upload: UploadFile,
    store,
    owner_id: str,
    max_bytes: int,
    kind: str = "video",
):
    """Stream an upload to disk in bounded chunks and return its signature."""
    video_id, destination = store.allocate_upload(upload.filename, owner_id, kind=kind)
    total = 0
    signature = bytearray()
    try:
        with destination.open("wb") as output:
            while True:
                chunk = await upload.read(_UPLOAD_CHUNK_SIZE)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError("Upload exceeds maximum allowed size")
                if len(signature) < 32:
                    signature.extend(chunk[: 32 - len(signature)])
                output.write(chunk)
        metadata = store.register_disk_upload(
            video_id, destination, upload.filename, owner_id=owner_id, kind=kind
        )
        return metadata, bytes(signature)
    except Exception:
        destination.unlink(missing_ok=True)
        raise


async def _read_upload_bounded(upload: UploadFile, max_bytes: int) -> bytes:
    chunks = []
    total = 0
    while True:
        chunk = await upload.read(_UPLOAD_CHUNK_SIZE)
        if not chunk:
            return b"".join(chunks)
        total += len(chunk)
        if total > max_bytes:
            raise ValueError("Upload exceeds maximum allowed size")
        chunks.append(chunk)


@router.post("/api/upload")
async def upload_video(
    file: UploadFile = File(...), user: User = Depends(get_current_user)
):
    """Upload a video file.

    Returns video_id and metadata.
    """
    # Validate file extension
    ext = "." + file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    is_audio = ext in SUPPORTED_AUDIO_FORMATS
    if ext not in SUPPORTED_FORMATS and not is_audio:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported format '{ext}'. Supported: {SUPPORTED_FORMATS | SUPPORTED_AUDIO_FORMATS}",
        )

    # Storage quota and streaming upload. The browser/server never holds the
    # complete (up to 500 MB) file in RAM.
    limit_bytes = MAX_TOTAL_STORAGE_MB * 1024 * 1024
    max_file_bytes = MAX_VIDEO_SIZE_MB * 1024 * 1024
    if file_store.total_upload_bytes() + max_file_bytes > limit_bytes:
        job_manager.cleanup_old_jobs(JOB_RETENTION_SEC)
    available_bytes = limit_bytes - file_store.total_upload_bytes()
    if available_bytes <= 0:
        raise HTTPException(
            status_code=507,
            detail=(
                "Armazenamento cheio. Tente novamente mais tarde ou remova "
                "trabalhos antigos."
            ),
        )

    try:
        metadata, signature = await _save_upload_streaming(
            file,
            file_store,
            owner_id=user.id,
            max_bytes=min(max_file_bytes, available_bytes),
            kind="audio" if is_audio else "video",
        )
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail=f"File too large. Max: {MAX_VIDEO_SIZE_MB} MB",
        )

    media_kind = "audio" if is_audio else "video"
    if not is_valid_signature(ext, signature, media_kind):
        file_store.delete_file(metadata["video_id"])
        raise HTTPException(
            status_code=400,
            detail="O conteudo do arquivo nao corresponde ao formato declarado.",
        )

    # Get video info
    try:
        media_info = (
            validate_audio_facts(Path(metadata["path"]))
            if is_audio
            else validate_video_facts(get_video_info(metadata["path"]))
        )
        metadata["audio_info" if is_audio else "video_info"] = media_info
        file_store.update_media_facts(metadata["video_id"], media_info)
    except Exception as e:
        file_store.delete_file(metadata["video_id"])
        raise HTTPException(status_code=400, detail=f"Invalid video file: {e}")

    return metadata


@router.post("/api/compress/{video_id}")
async def compress_video(video_id: str, user: User = Depends(get_current_user)):
    """Re-encode an already-uploaded video to reduce its file size.

    Uses H.264 (libx264) with CRF 18 for a visually-lossless result.
    Only replaces the stored file if the compressed version is actually
    smaller. Returns the old and new sizes so the frontend can show them.
    """
    file_info = file_store.get_file(video_id)
    if not file_info:
        raise HTTPException(status_code=404, detail=f"Video {video_id} not found")
    # Per-user access: only the uploader (or an admin) may compress it.
    if not user.is_admin and file_info.get("owner_id") != user.id:
        raise HTTPException(status_code=404, detail=f"Video {video_id} not found")

    src_path = Path(file_info["path"])
    if not src_path.exists():
        raise HTTPException(status_code=404, detail="Arquivo de video nao encontrado")

    original_size = src_path.stat().st_size
    original_mb = round(original_size / (1024 * 1024), 2)

    # Compress to a temp file next to the original (always .mp4 output)
    out_path = src_path.parent / f"{video_id}_compressed.mp4"

    cmd = [
        get_ffmpeg(),
        "-i", str(src_path),
        "-c:v", "libx264",
        "-preset", "slow",
        "-crf", "18",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        "-y", str(out_path),
    ]

    try:
        # FFmpeg is CPU/disk bound and must not run on the event-loop thread.
        # Keeping the route responsive prevents concurrent uploads from turning
        # into browser-level ``Failed to fetch`` errors while compression runs.
        async with _compress_semaphore:
            result = await asyncio.to_thread(
                subprocess.run, cmd, capture_output=True, text=True, timeout=600
            )
    except subprocess.TimeoutExpired:
        out_path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail="Timeout ao compactar o video")

    if result.returncode != 0 or not out_path.exists():
        out_path.unlink(missing_ok=True)
        logger.error(f"Compress failed for {video_id}: {result.stderr[:500]}")
        raise HTTPException(status_code=500, detail="Erro ao compactar o video")

    new_size = out_path.stat().st_size
    new_mb = round(new_size / (1024 * 1024), 2)

    # Only keep the compressed file if it's actually smaller
    if new_size >= original_size:
        out_path.unlink(missing_ok=True)
        return {
            "video_id": video_id,
            "compressed": False,
            "original_size_mb": original_mb,
            "new_size_mb": original_mb,
            "saved_mb": 0,
            "saved_percent": 0,
            "message": "O video ja esta otimizado; nenhuma reducao aplicada.",
        }

    metadata = file_store.replace_content(video_id, str(out_path))
    if not metadata:
        out_path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail="Erro ao salvar video compactado")

    saved_mb = round(original_mb - new_mb, 2)
    saved_percent = round((1 - new_size / original_size) * 100, 1)
    logger.info(
        f"Compressed {video_id}: {original_mb} MB -> {new_mb} MB "
        f"(-{saved_percent}%)"
    )

    return {
        "video_id": video_id,
        "compressed": True,
        "original_size_mb": original_mb,
        "new_size_mb": new_mb,
        "saved_mb": saved_mb,
        "saved_percent": saved_percent,
        "message": f"Video compactado: {original_mb} MB -> {new_mb} MB (-{saved_percent}%)",
    }


_SUPPORTED_IMAGE_FORMATS = {".jpg", ".jpeg", ".png"}


@router.post("/api/upload-image")
async def upload_image(
    file: UploadFile = File(...), user: User = Depends(get_current_user)
):
    """Upload a still image (JPG/PNG) to be processed by the image modules.

    Mirrors ``upload_video`` but for a single image: validates extension and
    magic bytes, enforces the storage quota, and confirms the bytes actually
    decode as an image before returning. Reuses ``video_id`` as the id so the
    rest of the pipeline/export flow is unchanged.
    """
    ext = "." + file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext not in _SUPPORTED_IMAGE_FORMATS:
        raise HTTPException(
            status_code=400,
            detail=f"Formato nao suportado '{ext}'. Use: {sorted(_SUPPORTED_IMAGE_FORMATS)}",
        )

    try:
        content = await _read_upload_bounded(file, MAX_IMAGE_SIZE_MB * 1024 * 1024)
    except ValueError:
        raise HTTPException(status_code=400, detail="Imagem muito grande. Max: 20 MB")

    # Magic-byte check: reject content whose real signature does not match the
    # claimed image extension before it ever hits disk.
    if not is_valid_signature(ext, content, "image"):
        raise HTTPException(
            status_code=400,
            detail="O conteudo do arquivo nao corresponde a uma imagem valida.",
        )
    try:
        validate_image_bytes(content)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Imagem invalida: {exc}")

    # Storage quota (DoS protection), same policy as video upload.
    limit_bytes = MAX_TOTAL_STORAGE_MB * 1024 * 1024
    if file_store.total_upload_bytes() + len(content) > limit_bytes:
        job_manager.cleanup_old_jobs(JOB_RETENTION_SEC)
    if file_store.total_upload_bytes() + len(content) > limit_bytes:
        raise HTTPException(
            status_code=507,
            detail=(
                "Armazenamento cheio. Tente novamente mais tarde ou remova "
                "trabalhos antigos."
            ),
        )

    # Save file (tagged with the uploader's id for per-user access control).
    metadata = file_store.save_upload(file.filename, content, owner_id=user.id)

    # Confirm the bytes actually decode as an image (analogous to get_video_info).
    try:
        import cv2
        import numpy as np
        img = cv2.imdecode(np.frombuffer(content, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError("cv2 could not decode the image")
        h, w = img.shape[:2]
        metadata["image_info"] = {"width": int(w), "height": int(h)}
        file_store.update_media_facts(metadata["video_id"], metadata["image_info"])
    except HTTPException:
        raise
    except Exception as e:
        file_store.delete_file(metadata["video_id"])
        raise HTTPException(status_code=400, detail=f"Imagem invalida: {e}")

    metadata["is_image"] = True
    return metadata


@router.post("/api/upload-reference-face")
async def upload_reference_face(
    file: UploadFile = File(...), user: User = Depends(get_current_user)
):
    """Upload a reference face image for targeted face attack.

    Extracts face embedding and saves it for later use during processing.
    Returns reference_id and face detection info.
    """
    ext = "." + file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
    if ext not in _SUPPORTED_IMAGE_FORMATS:
        raise HTTPException(
            status_code=400,
            detail=f"Formato nao suportado '{ext}'. Use: {sorted(_SUPPORTED_IMAGE_FORMATS)}",
        )

    try:
        content = await _read_upload_bounded(file, MAX_IMAGE_SIZE_MB * 1024 * 1024)
    except ValueError:
        raise HTTPException(status_code=400, detail="Imagem muito grande. Max: 20 MB")

    # Magic-byte check: reject content whose real signature does not match the
    # claimed image extension before it ever hits disk.
    if not is_valid_signature(ext, content, "image"):
        raise HTTPException(
            status_code=400,
            detail="O conteudo do arquivo nao corresponde a uma imagem valida.",
        )
    try:
        validate_image_bytes(content)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Imagem invalida: {exc}")

    # Save the image file (tagged with the uploader's id).
    metadata = file_store.save_upload(file.filename, content, owner_id=user.id)
    ref_id = metadata["video_id"]  # reuse video_id as reference_id
    image_path = metadata["path"]

    # Extract face embedding
    try:
        import cv2
        import numpy as np
        img_bgr = cv2.imdecode(
            np.frombuffer(Path(image_path).read_bytes(), np.uint8),
            cv2.IMREAD_COLOR,
        )
        if img_bgr is None:
            file_store.delete_file(ref_id)
            raise HTTPException(status_code=400, detail="Nao foi possivel ler a imagem")

        from backend.models.face_wrapper import detect_faces_cv
        boxes = detect_faces_cv(img_bgr)
        if not boxes:
            file_store.delete_file(ref_id)
            raise HTTPException(
                status_code=400,
                detail="Nenhum rosto detectado na imagem. Envie uma foto frontal com rosto visivel.",
            )

        # Use the largest detected face
        largest_box = max(boxes, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
        x1, y1, x2, y2 = largest_box

        # Expand bbox by 25% margin (same as attack pipeline)
        bw, bh = x2 - x1, y2 - y1
        mx, my = int(bw * 0.25), int(bh * 0.25)
        h_img, w_img = img_bgr.shape[:2]
        x1 = max(0, x1 - mx)
        y1 = max(0, y1 - my)
        x2 = min(w_img, x2 + mx)
        y2 = min(h_img, y2 + my)

        # Crop, resize, normalize, extract embedding
        import torch
        import torch.nn.functional as F
        from backend.models.face_wrapper import (
            face_forward_with_grad,
            FACE_MEAN, FACE_STD, FACE_INPUT_SIZE,
        )
        from backend.core.device import get_device

        face_crop = img_bgr[y1:y2, x1:x2]
        face_rgb = cv2.cvtColor(face_crop, cv2.COLOR_BGR2RGB)
        face_tensor = torch.from_numpy(face_rgb).float().permute(2, 0, 1).unsqueeze(0) / 255.0

        device = get_device()
        face_tensor = face_tensor.to(device)
        face_tensor = F.interpolate(
            face_tensor, size=(FACE_INPUT_SIZE, FACE_INPUT_SIZE),
            mode="bilinear", align_corners=False,
        )
        mean = FACE_MEAN.to(device)
        std = FACE_STD.to(device)
        face_norm = (face_tensor - mean) / std

        with torch.no_grad():
            embedding = face_forward_with_grad(face_norm)

        # Save embedding as .pt file alongside the image
        emb_path = Path(image_path).with_suffix(".pt")
        torch.save(embedding.cpu(), str(emb_path))

        logger.info(
            f"Reference face uploaded: {file.filename}, "
            f"{len(boxes)} face(s) detected, embedding saved to {emb_path}"
        )

        return {
            "reference_id": ref_id,
            "filename": file.filename,
            "faces_detected": len(boxes),
            "embedding_dim": embedding.shape[-1],
            "size_mb": metadata["size_mb"],
        }

    except HTTPException:
        raise
    except Exception as e:
        file_store.delete_file(ref_id)
        logger.error(f"Failed to extract face from reference image: {e}")
        raise HTTPException(
            status_code=400,
            detail=f"Erro ao processar imagem de referencia: {e}",
        )
