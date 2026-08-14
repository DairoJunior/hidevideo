import asyncio
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from backend.storage.resumable_upload import OffsetConflict, ResumableUploadService


class MemoryRepository:
    def __init__(self):
        self.rows = {}

    def reserve(self, **row):
        self.rows[row["upload_id"]] = dict(row, received_size=0, state="missing")
        return dict(self.rows[row["upload_id"]])

    def get_owned(self, upload_id, owner_id, include_incomplete=True):
        row = self.rows.get(upload_id)
        return dict(row) if row and row["owner_id"] == owner_id else None

    def advance_offset(self, upload_id, owner_id, expected_offset, received_size):
        row = self.rows.get(upload_id)
        if not row or row["owner_id"] != owner_id or row["received_size"] != expected_offset:
            return None
        row["received_size"] = received_size
        return dict(row)

    def mark_available(self, upload_id, size, checksum, media_facts=None, **extra):
        row = self.rows[upload_id]
        row.update(size=size, received_size=size, state="available", video_info=media_facts or {})
        return dict(row)

    def abort(self, upload_id, owner_id):
        row = self.rows.get(upload_id)
        if row and row["owner_id"] == owner_id:
            row["state"] = "deleted"
            return True
        return False

    def expired_incomplete(self, now):
        return [dict(row) for row in self.rows.values() if row.get("expired") and row["state"] == "missing"]

    def expired_unreferenced(self, now):
        return [dict(row) for row in self.rows.values()
                if row.get("expired") and row["state"] == "available" and not row.get("has_job")]


class AsyncBytes:
    def __init__(self, data):
        self.data = data
        self.used = False

    async def read(self, size):
        if self.used:
            return b""
        self.used = True
        return self.data


class StreamOnly:
    def __init__(self, chunks):
        self.chunks = chunks

    async def stream(self):
        for chunk in self.chunks:
            yield chunk


class MemoryObjectStore:
    def __init__(self, fail=False):
        self.deleted = []
        self.fail = fail

    def delete(self, key):
        if self.fail:
            raise RuntimeError("offline")
        self.deleted.append(key)
        return True


class ResumableUploadServiceTests(unittest.TestCase):
    def test_chunks_append_and_retry_is_idempotent(self):
        repo = MemoryRepository()
        with tempfile.TemporaryDirectory() as tmp:
            service = ResumableUploadService(repo, Path(tmp), chunk_size=8)
            started = service.start("u1", "movie.mp4", 12, "video/mp4")
            first = asyncio.run(service.append(started["upload_id"], "u1", 0, AsyncBytes(b"12345678")))
            retried = asyncio.run(service.append(started["upload_id"], "u1", 0, AsyncBytes(b"12345678")))
            second = asyncio.run(service.append(started["upload_id"], "u1", 8, AsyncBytes(b"abcd")))
            self.assertEqual((first["received_size"], retried["received_size"], second["received_size"]), (8, 8, 12))

    def test_wrong_forward_offset_is_rejected(self):
        repo = MemoryRepository()
        with tempfile.TemporaryDirectory() as tmp:
            service = ResumableUploadService(repo, Path(tmp), chunk_size=8)
            started = service.start("u1", "movie.mp4", 12, "video/mp4")
            with self.assertRaises(OffsetConflict):
                asyncio.run(service.append(started["upload_id"], "u1", 4, AsyncBytes(b"abcd")))

    def test_starlette_request_stream_is_supported(self):
        repo = MemoryRepository()
        with tempfile.TemporaryDirectory() as tmp:
            service = ResumableUploadService(repo, Path(tmp), chunk_size=8)
            started = service.start("u1", "movie.mp4", 8, "video/mp4")
            result = asyncio.run(service.append(
                started["upload_id"], "u1", 0, StreamOnly([b"1234", b"5678"])
            ))
            self.assertEqual(result["received_size"], 8)

    def test_expired_partial_files_are_deleted(self):
        repo = MemoryRepository()
        with tempfile.TemporaryDirectory() as tmp:
            service = ResumableUploadService(repo, Path(tmp), chunk_size=8)
            started = service.start("u1", "movie.mp4", 8, "video/mp4")
            repo.rows[started["upload_id"]]["expired"] = True
            self.assertEqual(service.cleanup_expired(datetime.now(timezone.utc)), 1)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_expired_complete_upload_without_job_is_deleted(self):
        repo = MemoryRepository()
        with tempfile.TemporaryDirectory() as tmp:
            service = ResumableUploadService(repo, Path(tmp), chunk_size=8)
            started = service.start("u1", "movie.mp4", 8, "video/mp4")
            asyncio.run(service.append(started["upload_id"], "u1", 0, AsyncBytes(b"12345678")))
            service.complete(started["upload_id"], "u1")
            repo.rows[started["upload_id"]]["expired"] = True

            self.assertEqual(service.cleanup_expired(datetime.now(timezone.utc)), 1)
            self.assertEqual(repo.rows[started["upload_id"]]["state"], "deleted")
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_expired_cloud_upload_is_deleted_before_catalog_row(self):
        repo = MemoryRepository()
        objects = MemoryObjectStore()
        with tempfile.TemporaryDirectory() as tmp:
            service = ResumableUploadService(repo, Path(tmp), chunk_size=8, object_store=objects)
            started = service.start("u1", "movie.mp4", 8, "video/mp4")
            asyncio.run(service.append(started["upload_id"], "u1", 0, AsyncBytes(b"12345678")))
            service.complete(started["upload_id"], "u1")
            repo.rows[started["upload_id"]].update(expired=True, object_key="uploads/u1/source.mp4")

            self.assertEqual(service.cleanup_expired(datetime.now(timezone.utc)), 1)
            self.assertEqual(objects.deleted, ["uploads/u1/source.mp4"])
            self.assertEqual(repo.rows[started["upload_id"]]["state"], "deleted")

    def test_failed_cloud_delete_is_retried_without_orphaning_object(self):
        repo = MemoryRepository()
        with tempfile.TemporaryDirectory() as tmp:
            service = ResumableUploadService(
                repo, Path(tmp), chunk_size=8, object_store=MemoryObjectStore(fail=True)
            )
            started = service.start("u1", "movie.mp4", 8, "video/mp4")
            asyncio.run(service.append(started["upload_id"], "u1", 0, AsyncBytes(b"12345678")))
            service.complete(started["upload_id"], "u1")
            repo.rows[started["upload_id"]].update(expired=True, object_key="uploads/u1/source.mp4")

            self.assertEqual(service.cleanup_expired(datetime.now(timezone.utc)), 0)
            self.assertEqual(repo.rows[started["upload_id"]]["state"], "available")

    def test_expired_complete_upload_with_job_is_preserved(self):
        repo = MemoryRepository()
        with tempfile.TemporaryDirectory() as tmp:
            service = ResumableUploadService(repo, Path(tmp), chunk_size=8)
            started = service.start("u1", "movie.mp4", 8, "video/mp4")
            asyncio.run(service.append(started["upload_id"], "u1", 0, AsyncBytes(b"12345678")))
            service.complete(started["upload_id"], "u1")
            repo.rows[started["upload_id"]].update(expired=True, has_job=True)

            self.assertEqual(service.cleanup_expired(datetime.now(timezone.utc)), 0)
            self.assertTrue(any(Path(tmp).iterdir()))


if __name__ == "__main__":
    unittest.main()
