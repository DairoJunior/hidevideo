"""PostgreSQL catalog for uploaded media; file bytes remain on disk."""

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, insert, select, update

from backend.persistence.database import Database
from backend.persistence.models import uploads


def _record(row):
    if not row:
        return None
    return {
        "upload_id": str(row["id"]), "owner_id": str(row["owner_id"]),
        "filename": row["original_filename"], "media_type": row["media_type"],
        "path": row["storage_path"], "size": row["byte_size"],
        "size_mb": round(row["byte_size"] / (1024 * 1024), 2),
        "video_info": row["media_facts"], "state": row["state"], "kind": row["kind"],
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

    def mark_available(self, upload_id, size, checksum, media_facts=None, **_extra):
        with self._database.get_session() as session:
            row = session.execute(update(uploads).where(uploads.c.id == uuid.UUID(upload_id)).values(
                byte_size=size, content_hash=checksum, media_facts=media_facts or {},
                state="available", updated_at=datetime.now(timezone.utc),
            ).returning(uploads)).mappings().one()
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

    def replace_content(self, upload_id, size, checksum, media_facts=None):
        return self.mark_available(upload_id, size=size, checksum=checksum, media_facts=media_facts)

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
