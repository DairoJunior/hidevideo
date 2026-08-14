import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.api.routes_upload import _read_upload_bounded, _save_upload_streaming
from backend.storage.file_store import FileStore


class MemoryUploadRepository:
    def __init__(self):
        self.records = {}

    def create_pending(self, **record):
        self.records[record["upload_id"]] = dict(record, state="pending")

    def get(self, upload_id):
        return self.records.get(upload_id)

    def exists(self, upload_id):
        return upload_id in self.records

    def mark_available(self, upload_id, **changes):
        self.records[upload_id].update(changes, state="available")
        return self.records[upload_id]

    def mark_deleted(self, upload_id):
        self.records.pop(upload_id, None)

    def total_available_bytes(self):
        return sum(r.get("size", 0) for r in self.records.values())


class ChunkOnlyUpload:
    """Fails if production tries to read an upload without a chunk size."""

    filename = "large.mp4"

    def __init__(self, chunks):
        self._chunks = iter(chunks)
        self.read_sizes = []

    async def read(self, size=-1):
        if size < 1:
            raise AssertionError("upload must be read in bounded chunks")
        self.read_sizes.append(size)
        return next(self._chunks, b"")


class StreamingUploadTests(unittest.TestCase):
    def test_upload_is_written_in_bounded_chunks_without_whole_file_read(self):
        chunks = [b"ftyp" + b"a" * 12, b"b" * 16, b"c" * 4]
        upload = ChunkOnlyUpload(chunks)

        with tempfile.TemporaryDirectory() as tmp:
            store = FileStore(repository=MemoryUploadRepository(), upload_root=Path(tmp))
            metadata, signature = asyncio.run(
                _save_upload_streaming(upload, store, owner_id="user-1", max_bytes=64)
            )

            self.assertEqual(Path(metadata["path"]).read_bytes(), b"".join(chunks))
            self.assertEqual(metadata["size"], 36)
            self.assertEqual(signature, b"".join(chunks)[:32])
            self.assertGreater(len(upload.read_sizes), 1)
            self.assertTrue(all(size <= 1024 * 1024 for size in upload.read_sizes))

    def test_oversized_stream_is_deleted_and_rejected(self):
        upload = ChunkOnlyUpload([b"a" * 16, b"b" * 16])
        with tempfile.TemporaryDirectory() as tmp:
            store = FileStore(repository=MemoryUploadRepository(), upload_root=Path(tmp))
            with self.assertRaisesRegex(ValueError, "exceeds maximum"):
                asyncio.run(
                    _save_upload_streaming(upload, store, owner_id="user-1", max_bytes=20)
                )
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_image_body_reader_never_requests_the_whole_upload(self):
        upload = ChunkOnlyUpload([b"a" * 8, b"b" * 8])
        content = asyncio.run(_read_upload_bounded(upload, 20))
        self.assertEqual(content, b"a" * 8 + b"b" * 8)
        self.assertTrue(all(size > 0 for size in upload.read_sizes))

    def test_image_body_reader_stops_at_the_limit(self):
        upload = ChunkOnlyUpload([b"a" * 12, b"b" * 12])
        with self.assertRaisesRegex(ValueError, "exceeds maximum"):
            asyncio.run(_read_upload_bounded(upload, 20))


if __name__ == "__main__":
    unittest.main()
