import unittest
import uuid
from contextlib import contextmanager


class _Repository:
    def __init__(self):
        self.rows = {}

    def get_by_idempotency(self, owner_id, key):
        return next((row for row in self.rows.values()
                     if row["owner_id"] == owner_id and row["idempotency_key"] == key), None)

    def get_owned(self, upload_id, owner_id, include_incomplete=True):
        row = self.rows.get(upload_id)
        return row if row and row["owner_id"] == owner_id else None

    def reserve_multipart(self, **values):
        existing = self.get_by_idempotency(values["owner_id"], values["idempotency_key"])
        if existing:
            return existing
        row = {
            **values,
            "size": 0,
            "state": "missing",
            "multipart_state": "multipart_uploading",
            "multipart_parts": {},
        }
        self.rows[values["upload_id"]] = row
        return row

    def mark_multipart_completing(self, upload_id, owner_id):
        row = self.get_owned(upload_id, owner_id)
        if not row or row["multipart_state"] != "multipart_uploading":
            return None
        row["multipart_state"] = "multipart_completing"
        return row

    def reopen_multipart(self, upload_id, owner_id):
        row = self.get_owned(upload_id, owner_id)
        if row and row["multipart_state"] == "multipart_completing":
            row["multipart_state"] = "multipart_uploading"
            return row
        return None

    def mark_uploaded_unverified(self, upload_id, owner_id, size, parts):
        row = self.get_owned(upload_id, owner_id)
        row.update(size=size, received_size=size, multipart_parts=parts,
                   multipart_state="uploaded_unverified")
        return row

    def mark_multipart_aborted(self, upload_id, owner_id):
        row = self.get_owned(upload_id, owner_id)
        if not row:
            return False
        row.update(state="deleted", multipart_state="deleted")
        return True

    def mark_multipart_available(self, upload_id, owner_id, size, checksum, media_facts):
        row = self.get_owned(upload_id, owner_id)
        if not row or row["multipart_state"] != "uploaded_unverified":
            return None
        row.update(size=size, received_size=size, content_hash=checksum,
                   video_info=media_facts, state="available", multipart_state="available")
        return row

    def mark_validation_failed(self, upload_id, owner_id, message):
        row = self.get_owned(upload_id, owner_id)
        row.update(state="deleted", multipart_state="rejected", validation_error=message)
        return row


class _Metadata:
    def __init__(self, key, size=20 * 1024 * 1024):
        self.key = key
        self.size = size
        self.etag = "complete"


class _Store:
    def __init__(self):
        self.created = []
        self.signed = []
        self.aborted = []
        self.completed = []
        self.deleted = []
        self.parts = {}
        self.fail_complete = False
        self.completed_metadata = None

    def create_multipart(self, key, content_type):
        upload_id = f"r2-{len(self.created) + 1}"
        self.created.append((key, content_type, upload_id))
        return upload_id

    def presign_upload_part(self, key, upload_id, part_number, expires_sec):
        self.signed.append((key, upload_id, part_number, expires_sec))
        return f"https://r2.example/{part_number}?signed=yes"

    def list_uploaded_parts(self, key, upload_id):
        return list(self.parts.get(upload_id, []))

    def complete_multipart(self, key, upload_id, parts):
        if self.fail_complete:
            raise OSError("connection lost")
        self.completed.append((key, upload_id, list(parts)))
        return _Metadata(key)

    def head(self, key):
        return self.completed_metadata

    def abort_multipart(self, key, upload_id):
        self.aborted.append((key, upload_id))

    def delete(self, key):
        self.deleted.append(key)
        return True


class MultipartUploadServiceTests(unittest.TestCase):
    def setUp(self):
        from backend.storage.multipart_upload import MultipartUploadService

        self.owner = str(uuid.uuid4())
        self.repository = _Repository()
        self.store = _Store()
        self.inspection = type("Inspection", (), {
            "byte_size": 20 * 1024 * 1024,
            "sha256": "a" * 64,
            "media_facts": {"duration_sec": 10},
        })()
        self.service = MultipartUploadService(
            self.repository,
            self.store,
            inspector=lambda row, store, root: self.inspection,
        )

    def test_start_generates_opaque_server_key_and_is_idempotent(self):
        first = self.service.start(
            self.owner, "movie.mp4", 20 * 1024 * 1024, "video/mp4", "video", "request-1"
        )
        replay = self.service.start(
            self.owner, "movie.mp4", 20 * 1024 * 1024, "video/mp4", "video", "request-1"
        )

        self.assertEqual(first["upload_id"], replay["upload_id"])
        self.assertEqual(len(self.store.created), 1)
        self.assertRegex(first["object_key"], rf"^uploads/{self.owner}/[0-9a-f-]+/original\.mp4$")
        self.assertNotIn("movie", first["object_key"])
        self.assertEqual(first["expected_parts"], 2)

    def test_conflicting_idempotency_declaration_is_rejected(self):
        self.service.start(self.owner, "a.mp4", 10, "video/mp4", "video", "same-key")
        with self.assertRaisesRegex(ValueError, "Idempotency"):
            self.service.start(self.owner, "b.mp4", 11, "video/mp4", "video", "same-key")

    def test_sign_parts_skips_completed_and_rejects_unowned_session(self):
        row = self.service.start(
            self.owner, "movie.mp4", 20 * 1024 * 1024, "video/mp4", "video", "sign-key"
        )
        r2_id = self.repository.rows[row["upload_id"]]["multipart_upload_id"]
        self.store.parts[r2_id] = [{"part_number": 1, "etag": "done", "size": 16}]

        signed = self.service.sign_parts(row["upload_id"], self.owner, [1, 2])

        self.assertEqual([item["part_number"] for item in signed], [2])
        with self.assertRaises(FileNotFoundError):
            self.service.sign_parts(row["upload_id"], str(uuid.uuid4()), [2])

    def test_complete_is_single_transition_and_records_verified_size(self):
        started = self.service.start(
            self.owner, "movie.mp4", 20 * 1024 * 1024, "video/mp4", "video", "complete"
        )
        parts = [
            {"part_number": 2, "etag": "etag-2"},
            {"part_number": 1, "etag": "etag-1"},
        ]
        completed = self.service.complete(started["upload_id"], self.owner, parts)

        self.assertEqual(completed["multipart_state"], "uploaded_unverified")
        self.assertEqual(completed["size"], 20 * 1024 * 1024)
        with self.assertRaisesRegex(ValueError, "state"):
            self.service.complete(started["upload_id"], self.owner, parts)

    def test_abort_is_owner_scoped_and_idempotent(self):
        started = self.service.start(
            self.owner, "movie.mp4", 10, "video/mp4", "video", "abort-key"
        )
        with self.assertRaises(FileNotFoundError):
            self.service.abort(started["upload_id"], str(uuid.uuid4()))
        self.assertTrue(self.service.abort(started["upload_id"], self.owner))
        self.assertTrue(self.service.abort(started["upload_id"], self.owner))
        self.assertEqual(len(self.store.aborted), 1)

    def test_validation_is_required_before_upload_becomes_available(self):
        started = self.service.start(
            self.owner, "movie.mp4", 20 * 1024 * 1024, "video/mp4", "video", "validate-key"
        )
        self.service.complete(started["upload_id"], self.owner, [
            {"part_number": 1, "etag": "etag-1"},
            {"part_number": 2, "etag": "etag-2"},
        ])

        available = self.service.validate_completed(started["upload_id"], self.owner)

        self.assertEqual(available["state"], "available")
        self.assertEqual(available["multipart_state"], "available")
        self.assertEqual(available["content_hash"], "a" * 64)

    def test_validation_must_acquire_global_admission_slot(self):
        class RejectingGate:
            @contextmanager
            def acquire(self):
                from backend.storage.multipart_upload import ValidationCapacityExceeded
                raise ValidationCapacityExceeded("busy")
                yield

        started = self.service.start(
            self.owner, "movie.mp4", 20 * 1024 * 1024, "video/mp4", "video", "gate-key"
        )
        self.service.complete(started["upload_id"], self.owner, [
            {"part_number": 1, "etag": "etag-1"},
            {"part_number": 2, "etag": "etag-2"},
        ])
        self.service.validation_gate = RejectingGate()

        with self.assertRaisesRegex(Exception, "busy"):
            self.service.validate_completed(started["upload_id"], self.owner)

    def test_failed_completion_reopens_session_when_r2_has_no_object(self):
        started = self.service.start(
            self.owner, "movie.mp4", 20 * 1024 * 1024, "video/mp4", "video", "retry-complete"
        )
        self.store.fail_complete = True
        with self.assertRaisesRegex(OSError, "connection lost"):
            self.service.complete(started["upload_id"], self.owner, [
                {"part_number": 1, "etag": "etag-1"},
                {"part_number": 2, "etag": "etag-2"},
            ])
        self.assertEqual(
            self.repository.rows[started["upload_id"]]["multipart_state"],
            "multipart_uploading",
        )

    def test_lost_completion_response_accepts_object_already_present_in_r2(self):
        started = self.service.start(
            self.owner, "movie.mp4", 20 * 1024 * 1024, "video/mp4", "video", "lost-response"
        )
        self.store.fail_complete = True
        self.store.completed_metadata = _Metadata(
            self.repository.rows[started["upload_id"]]["object_key"]
        )
        completed = self.service.complete(started["upload_id"], self.owner, [
            {"part_number": 1, "etag": "etag-1"},
            {"part_number": 2, "etag": "etag-2"},
        ])
        self.assertEqual(completed["multipart_state"], "uploaded_unverified")


if __name__ == "__main__":
    unittest.main()
