import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.api.routes_upload import _save_upload_streaming
from backend.storage.file_store import FileStore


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
            store = FileStore()
            with patch("backend.storage.file_store.UPLOAD_DIR", Path(tmp)):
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
            store = FileStore()
            with patch("backend.storage.file_store.UPLOAD_DIR", Path(tmp)):
                with self.assertRaisesRegex(ValueError, "exceeds maximum"):
                    asyncio.run(
                        _save_upload_streaming(upload, store, owner_id="user-1", max_bytes=20)
                    )
                self.assertEqual(list(Path(tmp).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
