import tempfile
import unittest
import os
from pathlib import Path
from unittest.mock import patch

from backend.storage.file_store import FileStore


class MemoryRepository:
    def __init__(self):
        self.records = {}

    def create_pending(self, **record):
        self.records[record["upload_id"]] = dict(record, id=record["upload_id"], state="missing")

    def exists(self, upload_id):
        return upload_id in self.records

    def get(self, upload_id):
        row = self.records.get(upload_id)
        return dict(row) if row and row.get("state") == "available" else None

    def mark_available(self, upload_id, **changes):
        self.records[upload_id].update(changes, state="available")
        return dict(self.records[upload_id])

    def replace_content(self, upload_id, **changes):
        return self.mark_available(upload_id, **changes)

    def mark_deleted(self, upload_id):
        self.records[upload_id]["state"] = "deleted"

    def total_available_bytes(self):
        return 0


class FakeObjectStore:
    def __init__(self):
        self.objects = {}

    def put_file(self, key, path):
        self.objects[key] = Path(path).read_bytes()

    def download_file(self, key, destination):
        Path(destination).parent.mkdir(parents=True, exist_ok=True)
        Path(destination).write_bytes(self.objects[key])

    def delete(self, key):
        return self.objects.pop(key, None) is not None


class R2MediaFlowTests(unittest.TestCase):
    def test_finalized_upload_is_streamed_to_private_object_store(self):
        repository = MemoryRepository()
        object_store = FakeObjectStore()
        with tempfile.TemporaryDirectory() as root:
            store = FileStore(repository, Path(root), object_store=object_store)
            upload_id, path = store.allocate_upload("clip.mp4", "owner-1")
            path.write_bytes(b"video-bytes")
            record = store.register_disk_upload(upload_id, path, "clip.mp4", "owner-1")

        self.assertEqual(record["storage_backend"], "r2")
        self.assertEqual(record["video_id"], upload_id)
        self.assertEqual(record["upload_id"], upload_id)
        self.assertEqual(object_store.objects[record["object_key"]], b"video-bytes")

    def test_local_s3_upload_is_not_mislabeled_as_production_r2(self):
        repository = MemoryRepository()
        object_store = FakeObjectStore()
        with tempfile.TemporaryDirectory() as root, patch.dict(
            os.environ, {"OBJECT_STORAGE_BACKEND": "s3-local"}, clear=False
        ):
            store = FileStore(repository, Path(root), object_store=object_store)
            upload_id, path = store.allocate_upload("clip.mp4", "owner-1")
            path.write_bytes(b"local-video")
            record = store.register_disk_upload(upload_id, path, "clip.mp4", "owner-1")

        self.assertEqual(record["storage_backend"], "s3-local")

    def test_disk_backend_never_constructs_an_object_store_from_stale_r2_values(self):
        repository = MemoryRepository()
        with tempfile.TemporaryDirectory() as root, patch.dict(
            os.environ,
            {
                "OBJECT_STORAGE_BACKEND": "disk",
                "R2_ENDPOINT_URL": "https://stale.example.invalid",
            },
            clear=False,
        ):
            store = FileStore(repository, Path(root))
            upload_id, path = store.allocate_upload("clip.mp4", "owner-1")
            path.write_bytes(b"local-video")
            record = store.register_disk_upload(upload_id, path, "clip.mp4", "owner-1")

        self.assertEqual(record["storage_backend"], "disk")
        self.assertIsNone(record["object_key"])

    def test_missing_local_file_is_restored_from_private_object_store(self):
        repository = MemoryRepository()
        object_store = FakeObjectStore()
        with tempfile.TemporaryDirectory() as root:
            store = FileStore(repository, Path(root), object_store=object_store)
            upload_id, path = store.allocate_upload("clip.mp4", "owner-1")
            path.write_bytes(b"video-bytes")
            record = store.register_disk_upload(upload_id, path, "clip.mp4", "owner-1")
            path.unlink()

            restored = store.get_file(upload_id)

            self.assertEqual(Path(restored["path"]).read_bytes(), b"video-bytes")
            self.assertEqual(restored["object_key"], record["object_key"])

    def test_existing_local_record_remains_readable_without_r2(self):
        repository = MemoryRepository()
        with tempfile.TemporaryDirectory() as root:
            store = FileStore(repository, Path(root), object_store=None)
            upload_id, path = store.allocate_upload("legacy.mp4", "owner-1")
            path.write_bytes(b"legacy")
            store.register_disk_upload(upload_id, path, "legacy.mp4", "owner-1")

            self.assertEqual(Path(store.get_file(upload_id)["path"]).read_bytes(), b"legacy")

    def test_delete_removes_local_and_private_copies(self):
        repository = MemoryRepository()
        object_store = FakeObjectStore()
        with tempfile.TemporaryDirectory() as root:
            store = FileStore(repository, Path(root), object_store=object_store)
            upload_id, path = store.allocate_upload("clip.mp4", "owner-1")
            path.write_bytes(b"video")
            record = store.register_disk_upload(upload_id, path, "clip.mp4", "owner-1")
            store.delete_file(upload_id)

            self.assertFalse(path.exists())
            self.assertNotIn(record["object_key"], object_store.objects)


if __name__ == "__main__":
    unittest.main()
