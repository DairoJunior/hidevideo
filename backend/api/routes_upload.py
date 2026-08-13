"""Upload endpoint."""

import logging
import subprocess
from pathlib import Path

from fastapi import APIRouter, Depends, File, UploadFile, HTTPException

from backend.auth.dependencies import get_current_user
from backend.auth.models import User
from backend.config import (
    JOB_RETENTION_SEC,
    MAX_TOTAL_STORAGE_MB,
    MAX_VIDEO_SIZE_MB,
    SUPPORTED_FORMATS,
)
from backend.core.ffmpeg_path import get_ffmpeg
from backend.core.job_manager import job_manager
from backend.core.magic_bytes import is_valid_signature
from backend.core.video_io import get_video_info
from backend.storage.file_store import file_store

logger = logging.getLogger(__name__)

router = APIRouter()

_UPLOAD_CHUNK_SIZE = 1024 * 1024


async def _save_upload_streaming(
    upload: UploadFile,
    store,
    owner_id: str,
    max_bytes: int,
):
    """Stream an upload to disk in bounded chunks and return its signature."""
    video_id, destination = store.allocate_upload(upload.filename, owner_id)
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
            video_id, destination, upload.filename, owner_id=owner_id
        )
        return metadata, bytes(signature)
    except Exception:
        destination.unlink(missing_ok=True)
        raise


@router.post("/api/upload")
async def upload_video(
    file: UploadFile = File(...), user: User = Depends(get_current_user)
):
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
        )
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail=f"File too large. Max: {MAX_VIDEO_SIZE_MB} MB",
        )

    if not is_valid_signature(ext, signature, "video"):
        file_store.delete_file(metadata["video_id"])
        raise HTTPException(
            status_code=400,
            detail="O conteudo do arquivo nao corresponde a um video valido.",
        )

    # Get video info
    try:
        video_info = get_video_info(metadata["path"])
        metadata["video_info"] = video_info
        file_store.update_media_facts(metadata["video_id"], video_info)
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
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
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

    content = await file.read()
    size_mb = len(content) / (1024 * 1024)
    if size_mb > 20:
        raise HTTPException(status_code=400, detail="Imagem muito grande. Max: 20 MB")

    # Magic-byte check: reject content whose real signature does not match the
    # claimed image extension before it ever hits disk.
    if not is_valid_signature(ext, content, "image"):
        raise HTTPException(
            status_code=400,
            detail="O conteudo do arquivo nao corresponde a uma imagem valida.",
        )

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

    content = await file.read()
    size_mb = len(content) / (1024 * 1024)
    if size_mb > 20:
        raise HTTPException(status_code=400, detail="Imagem muito grande. Max: 20 MB")

    # Magic-byte check: reject content whose real signature does not match the
    # claimed image extension before it ever hits disk.
    if not is_valid_signature(ext, content, "image"):
        raise HTTPException(
            status_code=400,
            detail="O conteudo do arquivo nao corresponde a uma imagem valida.",
        )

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
