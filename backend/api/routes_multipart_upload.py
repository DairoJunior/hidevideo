"""Authenticated control plane for direct private R2 multipart uploads."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from backend.auth.dependencies import get_current_user
from backend.auth.models import User
from backend.config import (
    DIRECT_R2_UPLOAD_ENABLED,
    MAX_VIDEO_SIZE_MB,
    MULTIPART_MAX_CONCURRENT_VALIDATIONS,
)
from backend.persistence.database import get_database
from backend.storage.multipart_upload import (
    MultipartUploadService,
    PostgresValidationGate,
    ValidationCapacityExceeded,
)
from backend.storage.object_store import ObjectStore
from backend.storage.upload_repository import UploadRepository


router = APIRouter()


class StartMultipartRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=512)
    size: int = Field(gt=0, le=MAX_VIDEO_SIZE_MB * 1024 * 1024)
    media_type: str = Field(default="application/octet-stream", max_length=128)
    kind: Literal["video", "image", "audio"]
    idempotency_key: str = Field(min_length=8, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")


class SignPartsRequest(BaseModel):
    part_numbers: list[int] = Field(min_length=1, max_length=64)


class CompletedPart(BaseModel):
    part_number: int = Field(ge=1, le=10000)
    etag: str = Field(min_length=1, max_length=256)


class CompleteMultipartRequest(BaseModel):
    parts: list[CompletedPart] = Field(min_length=1, max_length=10000)


def multipart_service_disabled():
    raise HTTPException(status_code=503, detail="Upload direto temporariamente indisponivel")


def _multipart_service():
    if not DIRECT_R2_UPLOAD_ENABLED:
        return multipart_service_disabled()
    try:
        database = get_database()
        return MultipartUploadService(
            UploadRepository(database),
            ObjectStore.from_environment(),
            validation_gate=PostgresValidationGate(
                database, MULTIPART_MAX_CONCURRENT_VALIDATIONS
            ),
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Armazenamento temporariamente indisponivel") from exc


def _public_start(row):
    return {
        "upload_id": row["upload_id"],
        "part_size": row["part_size"],
        "expected_parts": row["expected_parts"],
        "completed_parts": row.get("completed_parts", []),
        "state": row.get("multipart_state", "multipart_uploading"),
    }


def _translate(error):
    if isinstance(error, FileNotFoundError):
        raise HTTPException(status_code=404, detail="Upload nao encontrado") from error
    if isinstance(error, ValidationCapacityExceeded):
        raise HTTPException(
            status_code=429,
            detail="Validação ocupada. Tente novamente em alguns segundos.",
            headers={"Retry-After": "5"},
        ) from error
    if isinstance(error, ValueError):
        raise HTTPException(status_code=400, detail=str(error)) from error
    raise HTTPException(status_code=503, detail="Armazenamento temporariamente indisponivel") from error


@router.post("/api/multipart/start")
async def start_multipart(
    payload: StartMultipartRequest,
    user: User = Depends(get_current_user),
    service=Depends(_multipart_service),
):
    try:
        row = await run_in_threadpool(
            service.start,
            user.id,
            payload.filename,
            payload.size,
            payload.media_type,
            payload.kind,
            payload.idempotency_key,
        )
        return _public_start(row)
    except Exception as error:
        return _translate(error)


@router.post("/api/multipart/{upload_id}/parts/sign")
async def sign_multipart_parts(
    upload_id: str,
    payload: SignPartsRequest,
    user: User = Depends(get_current_user),
    service=Depends(_multipart_service),
):
    try:
        parts = await run_in_threadpool(
            service.sign_parts, upload_id, user.id, payload.part_numbers
        )
        return {"parts": parts}
    except Exception as error:
        return _translate(error)


@router.get("/api/multipart/{upload_id}")
async def multipart_status(
    upload_id: str,
    user: User = Depends(get_current_user),
    service=Depends(_multipart_service),
):
    try:
        row = await run_in_threadpool(service.status, upload_id, user.id)
        return _public_start(row)
    except Exception as error:
        return _translate(error)


@router.post("/api/multipart/{upload_id}/complete")
async def complete_multipart(
    upload_id: str,
    payload: CompleteMultipartRequest,
    user: User = Depends(get_current_user),
    service=Depends(_multipart_service),
):
    try:
        await run_in_threadpool(
            service.complete,
            upload_id,
            user.id,
            [part.model_dump() for part in payload.parts],
        )
        row = await run_in_threadpool(service.validate_completed, upload_id, user.id)
        return {
            "upload_id": row["upload_id"],
            "state": row["multipart_state"],
            "size": row["size"],
            "media_info": row.get("video_info") or {},
        }
    except Exception as error:
        return _translate(error)


@router.delete("/api/multipart/{upload_id}")
async def abort_multipart(
    upload_id: str,
    user: User = Depends(get_current_user),
    service=Depends(_multipart_service),
):
    try:
        result = await run_in_threadpool(service.abort, upload_id, user.id)
        return {"ok": bool(result)}
    except Exception as error:
        return _translate(error)
