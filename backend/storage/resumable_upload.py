"""Bounded, disk-backed resumable uploads for Cloudflare-sized requests."""

import hashlib
import logging
import mimetypes
import uuid
from pathlib import Path

logger = logging.getLogger(__name__)


class OffsetConflict(Exception):
    def __init__(self, committed_offset):
        self.committed_offset = committed_offset


class ResumableUploadService:
    def __init__(self, repository, upload_root, chunk_size=8 * 1024 * 1024,
                 max_size=500 * 1024 * 1024, object_store=None):
        self.repository = repository
        self.root = Path(upload_root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.chunk_size = chunk_size
        self.max_size = max_size
        self.object_store = object_store

    def _paths(self, row):
        final = (self.root / row["path"]).resolve()
        if self.root not in final.parents:
            raise ValueError("Upload path escapes configured storage root")
        return final, final.with_suffix(final.suffix + ".part")

    def start(self, owner_id, filename, expected_size, media_type=None, kind="video"):
        if expected_size < 1 or expected_size > self.max_size:
            raise ValueError("Invalid upload size")
        upload_id = str(uuid.uuid4())
        ext = Path(filename).suffix.lower() or ".mp4"
        row = self.repository.reserve(
            upload_id=upload_id, owner_id=owner_id, filename=filename,
            media_type=media_type or mimetypes.guess_type(filename)[0] or "application/octet-stream",
            path=f"{upload_id}{ext}", kind=kind, expected_size=expected_size,
        )
        _, partial = self._paths(row)
        partial.touch(exist_ok=False)
        return {**row, "chunk_size": self.chunk_size}

    def status(self, upload_id, owner_id):
        return self.repository.get_owned(upload_id, owner_id, include_incomplete=True)

    async def append(self, upload_id, owner_id, offset, stream):
        row = self.status(upload_id, owner_id)
        if not row:
            raise FileNotFoundError(upload_id)
        committed = int(row.get("received_size") or 0)
        if offset < committed:
            return row
        if offset != committed:
            raise OffsetConflict(committed)
        final, partial = self._paths(row)
        written = 0
        async def incoming_chunks():
            if hasattr(stream, "read"):
                while True:
                    value = await stream.read(min(1024 * 1024, self.chunk_size + 1))
                    if not value:
                        break
                    yield value
            else:
                async for value in stream.stream():
                    if value:
                        yield value
        with partial.open("ab") as output:
            async for chunk in incoming_chunks():
                written += len(chunk)
                if written > self.chunk_size or committed + written > row["expected_size"]:
                    output.truncate(committed)
                    raise ValueError("Chunk exceeds allowed size")
                output.write(chunk)
        updated = self.repository.advance_offset(upload_id, owner_id, committed, committed + written)
        if not updated:
            with partial.open("r+b") as output:
                output.truncate(committed)
            latest = self.status(upload_id, owner_id)
            raise OffsetConflict(int(latest.get("received_size") or 0))
        return updated

    def complete(self, upload_id, owner_id):
        row = self.status(upload_id, owner_id)
        if not row:
            raise FileNotFoundError(upload_id)
        if row["received_size"] != row["expected_size"]:
            raise OffsetConflict(row["received_size"])
        final, partial = self._paths(row)
        if partial.stat().st_size != row["expected_size"]:
            raise ValueError("Partial file size mismatch")
        partial.replace(final)
        digest = hashlib.sha256()
        with final.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        result = self.repository.mark_available(upload_id, final.stat().st_size, digest.hexdigest(), {})
        result = dict(result)
        result["path"] = str(final)
        return result

    def abort(self, upload_id, owner_id):
        row = self.status(upload_id, owner_id)
        if not row:
            raise FileNotFoundError(upload_id)
        final, partial = self._paths(row)
        partial.unlink(missing_ok=True)
        final.unlink(missing_ok=True)
        self.repository.abort(upload_id, owner_id)

    def cleanup_expired(self, now):
        rows = self.repository.expired_incomplete(now)
        rows.extend(self.repository.expired_unreferenced(now))
        removed = 0
        for row in rows:
            try:
                if row.get("object_key") and self.object_store is not None:
                    self.object_store.delete(row["object_key"])
            except Exception as exc:
                # Leave the database row available so the next janitor pass can
                # retry; never orphan a private cloud object silently.
                logger.warning("Unable to delete expired R2 upload %s: %s", row["upload_id"], exc)
                continue
            final, partial = self._paths(row)
            partial.unlink(missing_ok=True)
            final.unlink(missing_ok=True)
            self.repository.abort(row["upload_id"], row["owner_id"])
            removed += 1
        return removed
