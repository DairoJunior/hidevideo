"""PostgreSQL catalog for uploaded media; file bytes remain on disk."""

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import case, func, insert, or_, select, update

from backend.persistence.database import Database
from backend.persistence.models import jobs, uploads
from backend.config import (
    MAX_INCOMPLETE_UPLOADS_PER_USER,
    MAX_TOTAL_STORAGE_MB,
    get_object_storage_backend,
)


def _within_retention():
    """Rows a quota should still be charged for.

    Anything already past ``expires_at`` is excluded, so a row that the
    retention sweeps below cannot match stops occupying a slot rather than
    holding one permanently. Defence in depth against a stranded upload — the
    incident that motivated it was an upload left awaiting a verdict from a
    worker pool that did not exist, which no sweep here could see.
    """
    return or_(uploads.c.expires_at.is_(None), uploads.c.expires_at > func.now())


def _record(row):
    if not row:
        return None
    return {
        "upload_id": str(row["id"]), "owner_id": str(row["owner_id"]),
        "filename": row["original_filename"], "media_type": row["media_type"],
        "path": row["storage_path"], "size": row["byte_size"],
        "object_key": row.get("object_key"), "storage_backend": row.get("storage_backend"),
        "size_mb": round(row["byte_size"] / (1024 * 1024), 2),
        "video_info": row["media_facts"], "state": row["state"], "kind": row["kind"],
        "expected_size": row.get("expected_size"), "received_size": row.get("received_size", 0),
        "idempotency_key": row.get("idempotency_key"),
        "multipart_upload_id": row.get("multipart_upload_id"),
        "multipart_state": row.get("multipart_state"),
        "multipart_parts": row.get("multipart_parts") or {},
        "validation_error": row.get("validation_error"),
    }


class UploadRepository:
    def __init__(self, database: Database, retention_hours: int = 24):
        self._database = database
        self._retention = timedelta(hours=retention_hours)

    def create_pending(self, upload_id, owner_id, filename, media_type, path, kind="video"):
        now = datetime.now(timezone.utc)
        with self._database.get_session() as session:
            session.execute(insert(uploads).values(
                id=uuid.UUID(upload_id), owner_id=uuid.UUID(owner_id), kind=kind,
                original_filename=filename, media_type=media_type, storage_path=path,
                byte_size=0, content_hash="0" * 64, media_facts={}, state="missing",
                created_at=now, updated_at=now, expires_at=now + self._retention,
            ))

    def reserve(self, upload_id, owner_id, filename, media_type, path, kind, expected_size):
        now = datetime.now(timezone.utc)
        with self._database.get_session() as session:
            session.execute(select(func.pg_advisory_xact_lock(884212)))
            reserved = session.execute(select(func.coalesce(func.sum(case(
                (uploads.c.state == "missing", uploads.c.expected_size),
                else_=uploads.c.byte_size,
            )), 0)).where(
                uploads.c.state.in_(("missing", "available")),
                _within_retention(),
            )).scalar_one()
            incomplete = session.execute(select(func.count()).select_from(uploads).where(
                uploads.c.owner_id == uuid.UUID(owner_id), uploads.c.state == "missing",
                _within_retention(),
            )).scalar_one()
            if incomplete >= MAX_INCOMPLETE_UPLOADS_PER_USER:
                raise ValueError("Too many incomplete uploads for this account")
            if int(reserved or 0) + expected_size > MAX_TOTAL_STORAGE_MB * 1024 * 1024:
                raise ValueError("Storage quota exceeded")
            row = session.execute(insert(uploads).values(
                id=uuid.UUID(upload_id), owner_id=uuid.UUID(owner_id), kind=kind,
                original_filename=filename, media_type=media_type, storage_path=path,
                byte_size=0, expected_size=expected_size, received_size=0,
                content_hash="0" * 64, media_facts={}, state="missing",
                created_at=now, updated_at=now, expires_at=now + self._retention,
            ).returning(uploads)).mappings().one()
            return _record(row)

    def reserve_multipart(
        self,
        upload_id,
        owner_id,
        filename,
        media_type,
        kind,
        expected_size,
        idempotency_key,
        object_key,
        multipart_upload_id,
    ):
        now = datetime.now(timezone.utc)
        owner_uuid = uuid.UUID(owner_id)
        with self._database.get_session() as session:
            session.execute(select(func.pg_advisory_xact_lock(884213)))
            existing = session.execute(select(uploads).where(
                uploads.c.owner_id == owner_uuid,
                uploads.c.idempotency_key == idempotency_key,
            )).mappings().first()
            if existing:
                record = _record(existing)
                declared = (record["filename"], record["expected_size"], record["kind"])
                if declared != (filename, expected_size, kind):
                    raise ValueError("Idempotency key conflicts with another upload declaration")
                return record

            reserved = session.execute(select(func.coalesce(func.sum(case(
                (uploads.c.state == "missing", uploads.c.expected_size),
                else_=uploads.c.byte_size,
            )), 0)).where(
                uploads.c.state.in_(("missing", "available")),
                _within_retention(),
            )).scalar_one()
            incomplete = session.execute(select(func.count()).select_from(uploads).where(
                uploads.c.owner_id == owner_uuid,
                uploads.c.state == "missing",
                _within_retention(),
            )).scalar_one()
            if incomplete >= MAX_INCOMPLETE_UPLOADS_PER_USER:
                raise ValueError("Too many incomplete uploads for this account")
            if int(reserved or 0) + expected_size > MAX_TOTAL_STORAGE_MB * 1024 * 1024:
                raise ValueError("Storage quota exceeded")

            row = session.execute(insert(uploads).values(
                id=uuid.UUID(upload_id),
                owner_id=owner_uuid,
                kind=kind,
                original_filename=filename,
                media_type=media_type,
                storage_path=f"r2:{object_key}",
                object_key=object_key,
                storage_backend=get_object_storage_backend(),
                byte_size=0,
                expected_size=expected_size,
                received_size=0,
                content_hash="0" * 64,
                media_facts={},
                state="missing",
                idempotency_key=idempotency_key,
                multipart_upload_id=multipart_upload_id,
                multipart_state="multipart_uploading",
                multipart_parts={},
                created_at=now,
                updated_at=now,
                expires_at=now + self._retention,
            ).returning(uploads)).mappings().first()
            return _record(row)

    def get_owned(self, upload_id, owner_id, include_incomplete=True):
        conditions = [uploads.c.id == uuid.UUID(upload_id), uploads.c.owner_id == uuid.UUID(owner_id)]
        if not include_incomplete:
            conditions.append(uploads.c.state == "available")
        with self._database.get_session() as session:
            return _record(session.execute(select(uploads).where(*conditions)).mappings().first())

    def get_by_idempotency(self, owner_id, idempotency_key):
        with self._database.get_session() as session:
            row = session.execute(select(uploads).where(
                uploads.c.owner_id == uuid.UUID(owner_id),
                uploads.c.idempotency_key == idempotency_key,
            )).mappings().first()
            return _record(row)

    def mark_multipart_completing(self, upload_id, owner_id):
        with self._database.get_session() as session:
            row = session.execute(update(uploads).where(
                uploads.c.id == uuid.UUID(upload_id),
                uploads.c.owner_id == uuid.UUID(owner_id),
                uploads.c.multipart_state == "multipart_uploading",
            ).values(
                multipart_state="multipart_completing",
                updated_at=datetime.now(timezone.utc),
            ).returning(uploads)).mappings().first()
            return _record(row)

    def reopen_multipart(self, upload_id, owner_id):
        with self._database.get_session() as session:
            row = session.execute(update(uploads).where(
                uploads.c.id == uuid.UUID(upload_id),
                uploads.c.owner_id == uuid.UUID(owner_id),
                uploads.c.multipart_state == "multipart_completing",
            ).values(
                multipart_state="multipart_uploading",
                updated_at=datetime.now(timezone.utc),
            ).returning(uploads)).mappings().first()
            return _record(row)

    def mark_uploaded_unverified(self, upload_id, owner_id, size, parts):
        with self._database.get_session() as session:
            row = session.execute(update(uploads).where(
                uploads.c.id == uuid.UUID(upload_id),
                uploads.c.owner_id == uuid.UUID(owner_id),
                uploads.c.multipart_state == "multipart_completing",
            ).values(
                byte_size=size,
                received_size=size,
                multipart_parts=parts,
                multipart_state="uploaded_unverified",
                # The object is assembled, so `state` says the bytes are there;
                # `multipart_state` is what still says nobody has opened them.
                # Leaving this 'missing' charged the row against the account's
                # upload quota forever, because no retention sweep below matches
                # that shape. Mirrors MarkUploadedUnverified in
                # go/internal/uploads/uploads.go.
                state="available",
                upload_completed_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            ).returning(uploads)).mappings().first()
            return _record(row)

    def mark_multipart_aborted(self, upload_id, owner_id):
        with self._database.get_session() as session:
            result = session.execute(update(uploads).where(
                uploads.c.id == uuid.UUID(upload_id),
                uploads.c.owner_id == uuid.UUID(owner_id),
            ).values(
                state="deleted",
                multipart_state="deleted",
                updated_at=datetime.now(timezone.utc),
            ))
            return result.rowcount == 1

    def mark_multipart_available(self, upload_id, owner_id, size, checksum, media_facts):
        with self._database.get_session() as session:
            row = session.execute(update(uploads).where(
                uploads.c.id == uuid.UUID(upload_id),
                uploads.c.owner_id == uuid.UUID(owner_id),
                uploads.c.multipart_state == "uploaded_unverified",
            ).values(
                byte_size=size,
                received_size=size,
                content_hash=checksum,
                media_facts=media_facts,
                state="available",
                multipart_state="available",
                validation_error=None,
                updated_at=datetime.now(timezone.utc),
            ).returning(uploads)).mappings().first()
            return _record(row)

    def mark_validation_failed(self, upload_id, owner_id, message):
        with self._database.get_session() as session:
            row = session.execute(update(uploads).where(
                uploads.c.id == uuid.UUID(upload_id),
                uploads.c.owner_id == uuid.UUID(owner_id),
                uploads.c.multipart_state == "uploaded_unverified",
            ).values(
                state="deleted",
                multipart_state="rejected",
                validation_error=message,
                updated_at=datetime.now(timezone.utc),
            ).returning(uploads)).mappings().first()
            return _record(row)

    def latest_available(self, owner_id, now=None):
        """Return the owner's newest upload that is still inside retention."""
        now = now or datetime.now(timezone.utc)
        with self._database.get_session() as session:
            row = session.execute(select(uploads).where(
                uploads.c.owner_id == uuid.UUID(owner_id),
                uploads.c.state == "available",
                uploads.c.expires_at > now,
            ).order_by(uploads.c.created_at.desc()).limit(1)).mappings().first()
            return _record(row)

    def advance_offset(self, upload_id, owner_id, expected_offset, received_size):
        with self._database.get_session() as session:
            row = session.execute(update(uploads).where(
                uploads.c.id == uuid.UUID(upload_id), uploads.c.owner_id == uuid.UUID(owner_id),
                uploads.c.state == "missing", uploads.c.received_size == expected_offset,
                uploads.c.expected_size >= received_size,
            ).values(received_size=received_size, updated_at=datetime.now(timezone.utc)).returning(uploads)).mappings().first()
            return _record(row)

    def abort(self, upload_id, owner_id):
        with self._database.get_session() as session:
            result = session.execute(update(uploads).where(
                uploads.c.id == uuid.UUID(upload_id), uploads.c.owner_id == uuid.UUID(owner_id),
            ).values(state="deleted", updated_at=datetime.now(timezone.utc)))
            return result.rowcount == 1

    def expired_incomplete(self, now):
        with self._database.get_session() as session:
            rows = session.execute(select(uploads).where(
                uploads.c.state == "missing",
                uploads.c.multipart_state.is_(None),
                uploads.c.expires_at <= now,
            )).mappings().all()
            return [_record(row) for row in rows]

    def list_expired_multipart(self, now, limit=100):
        active = ("multipart_pending", "multipart_uploading", "multipart_completing")
        with self._database.get_session() as session:
            rows = session.execute(select(uploads).where(
                uploads.c.multipart_state.in_(active),
                uploads.c.expires_at <= now,
            ).order_by(uploads.c.expires_at).limit(max(1, min(int(limit), 500)))).mappings().all()
            return [_record(row) for row in rows]

    def expired_unreferenced(self, now):
        """Find completed uploads past retention that were never used by a job."""
        has_job = select(jobs.c.id).where(jobs.c.upload_id == uploads.c.id).exists()
        with self._database.get_session() as session:
            rows = session.execute(select(uploads).where(
                uploads.c.state == "available",
                uploads.c.expires_at <= now,
                ~has_job,
            )).mappings().all()
            return [_record(row) for row in rows]

    def mark_available(self, upload_id, size, checksum, media_facts=None, object_key=None, storage_backend=None, **_extra):
        values = dict(
            byte_size=size, content_hash=checksum, media_facts=media_facts or {},
            received_size=size, state="available", upload_completed_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        if object_key is not None:
            values["object_key"] = object_key
        if storage_backend is not None:
            values["storage_backend"] = storage_backend
        with self._database.get_session() as session:
            row = session.execute(update(uploads).where(
                uploads.c.id == uuid.UUID(upload_id)
            ).values(**values).returning(uploads)).mappings().one()
            return _record(row)

    def get(self, upload_id):
        with self._database.get_session() as session:
            row = session.execute(select(uploads).where(
                uploads.c.id == uuid.UUID(upload_id), uploads.c.state == "available"
            )).mappings().first()
            return _record(row)

    def exists(self, upload_id):
        """Return whether an upload reservation exists in any lifecycle state."""
        with self._database.get_session() as session:
            return session.execute(select(uploads.c.id).where(
                uploads.c.id == uuid.UUID(upload_id)
            )).first() is not None

    def replace_content(
        self, upload_id, size, checksum, media_facts=None,
        object_key=None, storage_backend=None,
    ):
        return self.mark_available(
            upload_id, size=size, checksum=checksum, media_facts=media_facts,
            object_key=object_key, storage_backend=storage_backend,
        )

    def mark_deleted(self, upload_id):
        with self._database.get_session() as session:
            session.execute(update(uploads).where(uploads.c.id == uuid.UUID(upload_id)).values(
                state="deleted", updated_at=datetime.now(timezone.utc)
            ))

    def total_available_bytes(self):
        with self._database.get_session() as session:
            return int(session.execute(select(func.coalesce(func.sum(uploads.c.byte_size), 0)).where(
                uploads.c.state == "available"
            )).scalar_one())
