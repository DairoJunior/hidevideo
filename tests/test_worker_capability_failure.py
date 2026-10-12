from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest
from sqlalchemy import create_engine

from backend.storage.job_repository import PostgresJobRepository


@pytest.mark.parametrize("owner,live,state,expected", [
    ("cpu-video-1", True, "processing", True),
    ("other-worker", True, "processing", False),
    ("cpu-video-1", False, "processing", False),
    ("cpu-video-1", True, "completed", False),
])
def test_capability_failure_requires_owner_and_live_processing_lease(owner, live, state, expected):
    job_id = UUID("00000000-0000-0000-0000-000000000020")
    engine = create_engine("sqlite://")
    now = datetime.now(timezone.utc)
    with engine.begin() as connection:
        connection.exec_driver_sql("ATTACH DATABASE ':memory:' AS hidevideo")
        connection.exec_driver_sql(
            "CREATE TABLE hidevideo.jobs (id TEXT, state TEXT, worker_id TEXT, "
            "lease_expires_at DATETIME, completed_at DATETIME, updated_at DATETIME, "
            "error_summary TEXT, message TEXT)"
        )
        connection.exec_driver_sql(
            "CREATE TABLE hidevideo.job_events (job_id TEXT, event_type TEXT, payload TEXT, created_at DATETIME)"
        )
        expiry = now + timedelta(hours=1 if live else -1)
        connection.exec_driver_sql(
            "INSERT INTO hidevideo.jobs (id, state, worker_id, lease_expires_at) VALUES (?, ?, ?, ?)",
            (job_id.hex, state, owner, expiry.replace(tzinfo=None).isoformat(sep=" ")),
        )
    class Database:
        @contextmanager
        def get_session(self):
            with engine.begin() as connection:
                yield connection
    repository = PostgresJobRepository(Database())
    assert hasattr(repository, "fail_owned"), "owned capability failure persistence is missing"
    assert repository.fail_owned(str(job_id), "cpu-video-1", "model_capability_unavailable") is expected
    with engine.connect() as connection:
        row = connection.exec_driver_sql("SELECT * FROM hidevideo.jobs").mappings().one()
        events = connection.exec_driver_sql("SELECT * FROM hidevideo.job_events").mappings().all()
    if expected:
        assert row["state"] == "failed"
        assert row["error_summary"] == "model_capability_unavailable"
        assert row["worker_id"] is None
        assert row["lease_expires_at"] is None
        assert row["completed_at"] is not None
        assert len(events) == 1
        assert events[0]["event_type"] == "failed"
        assert "model_capability_unavailable" in events[0]["payload"]
    else:
        assert row["state"] == state
        assert row["error_summary"] is None
        assert events == []
