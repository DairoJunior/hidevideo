from contextlib import contextmanager
from datetime import datetime, timezone
import uuid

import pytest
from sqlalchemy.dialects import postgresql


class _Mappings:
    def __init__(self, row=None, rows=None):
        self.row = row
        self.rows = rows or ([] if row is None else [row])

    def first(self):
        return self.row

    def all(self):
        return self.rows


class _Result:
    def __init__(self, row=None, rows=None):
        self.row = row
        self.rows = rows

    def mappings(self):
        return _Mappings(self.row, self.rows)


class _Session:
    def __init__(self, results=None):
        self.results = list(results or [])
        self.statements = []

    def execute(self, statement):
        self.statements.append(statement)
        return self.results.pop(0) if self.results else _Result()


class _Database:
    def __init__(self, results=None):
        self.session = _Session(results)

    @contextmanager
    def get_session(self):
        yield self.session


def _artifact(job_id):
    return {
        "artifact_id": "var01",
        "kind": "variation",
        "filename": "approved_clip-hv2-var01.mp4",
        "relative_path": "variations/var01.mp4",
        "object_key": f"results/o/{job_id}/artifacts/var01.mp4",
        "storage_backend": "r2",
        "byte_size": 12,
        "checksum": "a" * 64,
        "state": "available",
    }


def test_artifact_upsert_is_idempotent_on_job_and_artifact_id():
    from backend.storage.job_repository import PostgresJobRepository

    job_id = str(uuid.uuid4())
    database = _Database()
    repository = PostgresJobRepository(database)
    repository.upsert_artifacts(job_id, [_artifact(job_id)])
    repository.upsert_artifacts(job_id, [_artifact(job_id)])

    for statement in database.session.statements:
        sql = str(statement.compile(dialect=postgresql.dialect())).lower()
        assert "on conflict (job_id, artifact_id) do update" in sql


def test_artifact_lookup_is_scoped_by_job_and_artifact_id():
    from backend.storage.job_repository import PostgresJobRepository

    job_id = str(uuid.uuid4())
    row = dict(_artifact(job_id), job_id=uuid.UUID(job_id), created_at=datetime.now(timezone.utc), expires_at=None)
    database = _Database([_Result(row=row)])

    artifact = PostgresJobRepository(database).get_artifact(job_id, "var01")

    assert artifact.artifact_id == "var01"
    sql = str(database.session.statements[0].compile(dialect=postgresql.dialect())).lower()
    assert "job_artifacts.job_id" in sql
    assert "job_artifacts.artifact_id" in sql


@pytest.mark.parametrize("relative_path", ["/tmp/var01.mp4", "../var01.mp4", "variations/../var01.mp4"])
def test_artifact_paths_must_be_normalized_below_the_job_workspace(relative_path):
    from backend.storage.job_repository import PostgresJobRepository

    job_id = str(uuid.uuid4())
    artifact = _artifact(job_id)
    artifact["relative_path"] = relative_path
    with pytest.raises(ValueError):
        PostgresJobRepository(_Database()).upsert_artifacts(job_id, [artifact])
