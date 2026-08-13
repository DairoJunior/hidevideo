import tempfile
import unittest
import uuid
from pathlib import Path

from backend.storage.file_store import FileStore


class _MemoryRepository:
    def __init__(self):
        self.records = {}
        self.create_calls = 0

    def create_pending(self, **record):
        self.create_calls += 1
        if record["upload_id"] in self.records:
            raise ValueError("duplicate upload id")
        self.records[record["upload_id"]] = dict(record, state="pending")

    def mark_available(self, upload_id, **changes):
        self.records[upload_id].update(changes, state="available")
        return self.records[upload_id]

    def get(self, upload_id):
        record = self.records.get(upload_id)
        return record if record and record["state"] == "available" else None

    def exists(self, upload_id):
        return upload_id in self.records

    def mark_deleted(self, upload_id):
        if upload_id in self.records:
            self.records[upload_id]["state"] = "deleted"

    def replace_content(self, upload_id, **changes):
        return self.mark_available(upload_id, **changes)

    def total_available_bytes(self):
        return sum(r.get("size", 0) for r in self.records.values() if r["state"] == "available")


class PersistentFileStoreTests(unittest.TestCase):
    def test_finalizing_reserved_upload_does_not_insert_it_twice(self):
        repository = _MemoryRepository()
        with tempfile.TemporaryDirectory() as directory:
            store = FileStore(repository=repository, upload_root=directory)
            upload_id, destination = store.allocate_upload(
                "movie.mp4", "00000000-0000-0000-0000-000000000001"
            )
            destination.write_bytes(b"video")

            result = store.register_disk_upload(
                upload_id, destination, "movie.mp4",
                "00000000-0000-0000-0000-000000000001",
            )

        self.assertEqual(repository.create_calls, 1)
        self.assertEqual(result["state"], "available")

    def test_full_uuid_and_record_survive_store_reconstruction(self):
        repository = _MemoryRepository()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = FileStore(repository=repository, upload_root=root)
            upload_id, destination = first.allocate_upload("movie.mp4", "00000000-0000-0000-0000-000000000001")
            destination.write_bytes(b"video")
            first.register_disk_upload(upload_id, destination, "movie.mp4", "00000000-0000-0000-0000-000000000001")

            second = FileStore(repository=repository, upload_root=root)
            restored = second.get_file(upload_id)

        self.assertEqual(str(uuid.UUID(upload_id)), upload_id)
        self.assertEqual(restored["size"], 5)

    def test_repository_path_escape_is_rejected(self):
        repository = _MemoryRepository()
        repository.records[str(uuid.uuid4())] = {
            "upload_id": "bad", "path": "../secret", "filename": "bad.mp4",
            "size": 1, "owner_id": "u", "state": "available",
        }
        with tempfile.TemporaryDirectory() as directory:
            store = FileStore(repository=repository, upload_root=Path(directory))
            with self.assertRaisesRegex(ValueError, "storage root"):
                store._resolve_relative("../secret")


if __name__ == "__main__":
    unittest.main()
