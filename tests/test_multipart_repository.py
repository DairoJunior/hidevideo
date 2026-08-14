import importlib
import unittest
import uuid
from contextlib import contextmanager

from sqlalchemy.dialects import postgresql


class _Mappings:
    def __init__(self, row):
        self.row = row

    def first(self):
        return self.row


class _Result:
    def __init__(self, row=None, scalar=None):
        self.row = row
        self.scalar = scalar

    def mappings(self):
        return _Mappings(self.row)

    def scalar_one(self):
        return self.scalar


class _Session:
    def __init__(self, results):
        self.results = list(results)
        self.statements = []

    def execute(self, statement):
        self.statements.append(statement)
        return self.results.pop(0)


class _Database:
    def __init__(self, results):
        self.session = _Session(results)

    @contextmanager
    def get_session(self):
        yield self.session


def _multipart_row(owner_id, upload_id=None):
    return {
        "id": upload_id or uuid.uuid4(),
        "owner_id": uuid.UUID(owner_id),
        "kind": "video",
        "original_filename": "movie.mp4",
        "media_type": "video/mp4",
        "storage_path": "r2://pending",
        "object_key": "uploads/o/u/original.mp4",
        "storage_backend": "r2",
        "byte_size": 0,
        "expected_size": 20,
        "received_size": 0,
        "content_hash": "0" * 64,
        "media_facts": {},
        "state": "missing",
        "idempotency_key": "request-1",
        "multipart_upload_id": "r2-upload",
        "multipart_state": "multipart_uploading",
        "multipart_parts": {"1": "etag"},
        "validation_error": None,
    }


class MultipartPersistenceContractTests(unittest.TestCase):
    def test_revision_extends_distributed_worker_schema(self):
        migration = importlib.import_module(
            "backend.persistence.migrations.versions.0004_direct_r2_multipart"
        )
        self.assertEqual(migration.revision, "0004")
        self.assertEqual(migration.down_revision, "0003")

    def test_upload_catalog_tracks_recoverable_multipart_state(self):
        models = importlib.import_module("backend.persistence.models")
        self.assertTrue({
            "idempotency_key",
            "multipart_upload_id",
            "multipart_state",
            "multipart_parts",
            "validation_error",
        } <= set(models.uploads.c.keys()))

        names = {constraint.name for constraint in models.uploads.constraints}
        self.assertIn("uq_uploads_owner_idempotency", names)
        self.assertIn("ck_uploads_multipart_state", names)

    def test_active_multipart_expiry_lookup_is_indexed(self):
        models = importlib.import_module("backend.persistence.models")
        indexes = {index.name: index for index in models.uploads.indexes}
        where = indexes["ix_uploads_active_multipart_expiry"].dialect_options["postgresql"]["where"]
        self.assertIsNotNone(where)
        self.assertEqual(models.uploads.schema, "hidevideo")

    def test_idempotency_lookup_returns_recoverable_session(self):
        from backend.storage.upload_repository import UploadRepository

        owner_id = str(uuid.uuid4())
        upload_id = uuid.uuid4()
        row = _multipart_row(owner_id, upload_id)
        database = _Database([_Result(row)])

        result = UploadRepository(database).get_by_idempotency(owner_id, "request-1")

        self.assertEqual(result["upload_id"], str(upload_id))
        self.assertEqual(result["multipart_upload_id"], "r2-upload")
        self.assertEqual(result["multipart_parts"], {"1": "etag"})

    def test_completing_transition_requires_owner_and_uploading_state(self):
        from backend.storage.upload_repository import UploadRepository

        database = _Database([_Result(None)])
        result = UploadRepository(database).mark_multipart_completing(
            str(uuid.uuid4()), str(uuid.uuid4())
        )

        self.assertIsNone(result)
        sql = str(database.session.statements[0].compile(dialect=postgresql.dialect()))
        self.assertIn("uploads.owner_id", sql)
        self.assertIn("uploads.multipart_state", sql)

    def test_reservation_is_owner_idempotent_and_quota_checked(self):
        from backend.storage.upload_repository import UploadRepository

        owner_id = str(uuid.uuid4())
        upload_id = str(uuid.uuid4())
        row = _multipart_row(owner_id, uuid.UUID(upload_id))
        database = _Database([
            _Result(),
            _Result(None),
            _Result(scalar=0),
            _Result(scalar=0),
            _Result(row),
        ])

        result = UploadRepository(database).reserve_multipart(
            upload_id=upload_id,
            owner_id=owner_id,
            filename="movie.mp4",
            media_type="video/mp4",
            kind="video",
            expected_size=20,
            idempotency_key="request-1",
            object_key="uploads/o/u/original.mp4",
            multipart_upload_id="r2-upload",
        )

        self.assertEqual(result["upload_id"], upload_id)
        self.assertEqual(result["multipart_state"], "multipart_uploading")
        statements = [str(statement.compile(dialect=postgresql.dialect())) for statement in database.session.statements]
        self.assertTrue(any("idempotency_key" in sql and "owner_id" in sql for sql in statements))


if __name__ == "__main__":
    unittest.main()
