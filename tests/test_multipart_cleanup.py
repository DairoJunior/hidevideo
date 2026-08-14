import unittest
from datetime import datetime, timezone


class _Repository:
    def __init__(self, rows):
        self.rows = rows
        self.deleted = []

    def list_expired_multipart(self, now, limit=100):
        return self.rows[:limit]

    def mark_multipart_aborted(self, upload_id, owner_id):
        self.deleted.append((upload_id, owner_id))
        return True


class _Store:
    def __init__(self, fail=None):
        self.fail = fail
        self.aborted = []

    def abort_multipart(self, key, upload_id):
        if upload_id == self.fail:
            raise OSError("offline")
        self.aborted.append((key, upload_id))


class MultipartCleanupTests(unittest.TestCase):
    def test_cleanup_aborts_r2_before_marking_database_deleted(self):
        from backend.storage.multipart_upload import MultipartUploadService

        rows = [{
            "upload_id": "u1", "owner_id": "owner", "object_key": "uploads/o/u1/original.mp4",
            "multipart_upload_id": "r2-1", "multipart_state": "multipart_uploading",
        }]
        repository = _Repository(rows)
        store = _Store()

        removed = MultipartUploadService(repository, store).cleanup_expired(
            datetime.now(timezone.utc), limit=20
        )

        self.assertEqual(removed, 1)
        self.assertEqual(store.aborted, [("uploads/o/u1/original.mp4", "r2-1")])
        self.assertEqual(repository.deleted, [("u1", "owner")])

    def test_failed_r2_abort_remains_retryable_and_batch_is_bounded(self):
        from backend.storage.multipart_upload import MultipartUploadService

        rows = [{
            "upload_id": f"u{number}", "owner_id": "owner",
            "object_key": f"uploads/o/u{number}/original.mp4",
            "multipart_upload_id": f"r2-{number}", "multipart_state": "multipart_uploading",
        } for number in range(30)]
        repository = _Repository(rows)
        store = _Store(fail="r2-2")

        removed = MultipartUploadService(repository, store).cleanup_expired(
            datetime.now(timezone.utc), limit=5
        )

        self.assertEqual(removed, 4)
        self.assertEqual(len(repository.deleted), 4)
        self.assertNotIn(("u2", "owner"), repository.deleted)


if __name__ == "__main__":
    unittest.main()
