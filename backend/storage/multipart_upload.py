"""Control-plane orchestration for direct private R2 multipart uploads."""

import math
import logging
import re
import uuid
import threading
from contextlib import contextmanager
from pathlib import Path

from backend.config import (
    MAX_IMAGE_SIZE_MB,
    MAX_VIDEO_SIZE_MB,
    MULTIPART_PART_SIZE_BYTES,
    MULTIPART_URL_TTL_SEC,
    SUPPORTED_FORMATS,
    SUPPORTED_AUDIO_FORMATS,
    UPLOAD_DIR,
)
from backend.core.media_inspection import inspect_object


_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
_IDEMPOTENCY_RE = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")
logger = logging.getLogger(__name__)


class ValidationCapacityExceeded(RuntimeError):
    pass


class LocalValidationGate:
    """Bound validation even outside PostgreSQL-backed production services."""
    _semaphore = threading.BoundedSemaphore(2)

    @contextmanager
    def acquire(self):
        if not self._semaphore.acquire(blocking=False):
            raise ValidationCapacityExceeded("Media validation capacity is busy")
        try:
            yield
        finally:
            self._semaphore.release()


class PostgresValidationGate:
    """Cross-process validation slots backed by PostgreSQL advisory locks."""
    def __init__(self, database, slots=2, lock_base=884300):
        self.database = database
        self.slots = max(1, min(int(slots), 8))
        self.lock_base = int(lock_base)

    @contextmanager
    def acquire(self):
        from sqlalchemy import text

        with self.database.engine.connect() as connection:
            acquired = None
            for key in range(self.lock_base, self.lock_base + self.slots):
                locked = connection.execute(
                    text("select pg_try_advisory_lock(:key)"), {"key": key}
                ).scalar_one()
                if locked:
                    acquired = key
                    break
            if acquired is None:
                raise ValidationCapacityExceeded("Media validation capacity is busy")
            try:
                yield
            finally:
                connection.execute(
                    text("select pg_advisory_unlock(:key)"), {"key": acquired}
                )


class MultipartUploadService:
    def __init__(self, repository, object_store, inspector=inspect_object, workspace_root=None,
                 validation_gate=None):
        self.repository = repository
        self.object_store = object_store
        self.inspector = inspector
        self.workspace_root = Path(workspace_root or (UPLOAD_DIR / "validation"))
        self.validation_gate = validation_gate or LocalValidationGate()

    def _declaration(self, row):
        return row["filename"], int(row["expected_size"]), row["kind"]

    def _response(self, row):
        parts = self.object_store.list_uploaded_parts(
            row["object_key"], row["multipart_upload_id"]
        ) if row.get("multipart_upload_id") and row.get("multipart_state") in {
            "multipart_uploading", "multipart_completing"
        } else []
        return {
            **row,
            "expected_parts": math.ceil(int(row["expected_size"]) / MULTIPART_PART_SIZE_BYTES),
            "part_size": MULTIPART_PART_SIZE_BYTES,
            "completed_parts": parts,
        }

    def start(self, owner_id, filename, size, media_type, kind, idempotency_key):
        owner_id = str(uuid.UUID(owner_id))
        if not _IDEMPOTENCY_RE.fullmatch(idempotency_key or ""):
            raise ValueError("Idempotency key must contain 8 to 128 safe characters")
        extension = Path(filename).suffix.lower()
        allowed = (
            _IMAGE_EXTENSIONS if kind == "image"
            else SUPPORTED_AUDIO_FORMATS if kind == "audio"
            else SUPPORTED_FORMATS
        )
        if kind not in {"image", "video", "audio"} or extension not in allowed:
            raise ValueError("Unsupported media type for multipart upload")
        maximum = (MAX_IMAGE_SIZE_MB if kind == "image" else MAX_VIDEO_SIZE_MB) * 1024 * 1024
        if not 0 < int(size) <= maximum:
            raise ValueError(f"File exceeds the {maximum // (1024 * 1024)} MiB limit")

        existing = self.repository.get_by_idempotency(owner_id, idempotency_key)
        if existing:
            if self._declaration(existing) != (filename, int(size), kind):
                raise ValueError("Idempotency key conflicts with another upload declaration")
            return self._response(existing)

        upload_id = str(uuid.uuid4())
        object_key = f"uploads/{owner_id}/{upload_id}/original{extension}"
        r2_upload_id = self.object_store.create_multipart(
            object_key, media_type or "application/octet-stream"
        )
        try:
            row = self.repository.reserve_multipart(
                upload_id=upload_id,
                owner_id=owner_id,
                filename=filename,
                media_type=media_type or "application/octet-stream",
                kind=kind,
                expected_size=int(size),
                idempotency_key=idempotency_key,
                object_key=object_key,
                multipart_upload_id=r2_upload_id,
            )
        except Exception:
            self.object_store.abort_multipart(object_key, r2_upload_id)
            raise
        if row["upload_id"] != upload_id:
            self.object_store.abort_multipart(object_key, r2_upload_id)
        return self._response(row)

    def status(self, upload_id, owner_id):
        row = self.repository.get_owned(upload_id, owner_id)
        if not row:
            raise FileNotFoundError(upload_id)
        return self._response(row)

    def sign_parts(self, upload_id, owner_id, part_numbers):
        row = self.repository.get_owned(upload_id, owner_id)
        if not row:
            raise FileNotFoundError(upload_id)
        if row.get("multipart_state") != "multipart_uploading":
            raise ValueError("Multipart upload is not in an uploadable state")
        expected_parts = math.ceil(int(row["expected_size"]) / MULTIPART_PART_SIZE_BYTES)
        requested = sorted({int(number) for number in part_numbers})
        if not requested or any(number < 1 or number > expected_parts for number in requested):
            raise ValueError("Requested multipart part is outside the declared file")
        uploaded = {
            part["part_number"]
            for part in self.object_store.list_uploaded_parts(
                row["object_key"], row["multipart_upload_id"]
            )
        }
        return [
            {
                "part_number": number,
                "url": self.object_store.presign_upload_part(
                    row["object_key"], row["multipart_upload_id"], number,
                    MULTIPART_URL_TTL_SEC,
                ),
                "expires_in": MULTIPART_URL_TTL_SEC,
            }
            for number in requested if number not in uploaded
        ]

    def complete(self, upload_id, owner_id, parts):
        row = self.repository.mark_multipart_completing(upload_id, owner_id)
        if not row:
            owned = self.repository.get_owned(upload_id, owner_id)
            if not owned:
                raise FileNotFoundError(upload_id)
            raise ValueError("Multipart upload is not in a completable state")
        try:
            metadata = self.object_store.complete_multipart(
                row["object_key"], row["multipart_upload_id"], parts
            )
        except Exception:
            metadata = self.object_store.head(row["object_key"])
            if metadata is None or metadata.size != int(row["expected_size"]):
                self.repository.reopen_multipart(upload_id, owner_id)
                raise
        if metadata.size != int(row["expected_size"]):
            self.object_store.delete(row["object_key"])
            self.repository.mark_multipart_aborted(upload_id, owner_id)
            raise ValueError("Completed object size does not match the upload declaration")
        part_map = {str(int(part["part_number"])): str(part["etag"]).strip('"') for part in parts}
        return self.repository.mark_uploaded_unverified(
            upload_id, owner_id, metadata.size, part_map
        )

    def abort(self, upload_id, owner_id):
        row = self.repository.get_owned(upload_id, owner_id)
        if not row:
            raise FileNotFoundError(upload_id)
        if row.get("multipart_state") == "deleted":
            return True
        if row.get("multipart_state") in {"multipart_uploading", "multipart_completing"}:
            self.object_store.abort_multipart(row["object_key"], row["multipart_upload_id"])
        elif row.get("object_key"):
            self.object_store.delete(row["object_key"])
        return self.repository.mark_multipart_aborted(upload_id, owner_id)

    def validate_completed(self, upload_id, owner_id):
        row = self.repository.get_owned(upload_id, owner_id)
        if not row:
            raise FileNotFoundError(upload_id)
        if row.get("multipart_state") == "available":
            return row
        if row.get("multipart_state") != "uploaded_unverified":
            raise ValueError("Multipart upload is not ready for validation")
        with self.validation_gate.acquire():
            try:
                inspection = self.inspector(row, self.object_store, self.workspace_root)
                available = self.repository.mark_multipart_available(
                    upload_id,
                    owner_id,
                    inspection.byte_size,
                    inspection.sha256,
                    inspection.media_facts,
                )
                if not available:
                    raise ValueError("Multipart validation state changed concurrently")
                return available
            except Exception as error:
                try:
                    self.object_store.delete(row["object_key"])
                finally:
                    self.repository.mark_validation_failed(upload_id, owner_id, str(error)[:500])
                raise

    def cleanup_expired(self, now, limit=100):
        removed = 0
        for row in self.repository.list_expired_multipart(now, limit=limit):
            try:
                self.object_store.abort_multipart(
                    row["object_key"], row["multipart_upload_id"]
                )
            except Exception as error:
                logger.warning(
                    "Unable to abort expired multipart upload %s: %s",
                    row["upload_id"], type(error).__name__,
                )
                continue
            if self.repository.mark_multipart_aborted(row["upload_id"], row["owner_id"]):
                removed += 1
        return removed
