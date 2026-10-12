from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest
from sqlalchemy import Column, JSON, MetaData, String, Table, create_engine, insert
from sqlalchemy.dialects.postgresql import JSONB, UUID as UUIDType

from backend.persistence.models import jobs
from backend.storage.job_repository import PostgresJobRepository
from backend.workers.runner import WorkerRunner


class QueueDatabase:
    def __init__(self, *, stale=False, retired=False, worker_class="cpu-video"):
        self.engine = create_engine("sqlite://")
        metadata = MetaData(schema="hidevideo")
        fixture_jobs = Table("jobs", metadata, *[
            Column(c.name, JSON() if isinstance(c.type, JSONB) else
                   String(32) if isinstance(c.type, UUIDType) else c.type, nullable=True)
            for c in jobs.columns
        ])
        now = datetime.now(timezone.utc)
        with self.engine.begin() as connection:
            connection.exec_driver_sql("ATTACH DATABASE ':memory:' AS hidevideo")
            metadata.create_all(connection)
            connection.exec_driver_sql("CREATE TABLE hidevideo.job_events (job_id TEXT, event_type TEXT, payload TEXT, created_at DATETIME)")
            connection.exec_driver_sql("CREATE TABLE hidevideo.model_releases (id TEXT, active BOOLEAN)")
            connection.exec_driver_sql("INSERT INTO hidevideo.model_releases VALUES ('a', 0), ('b', 1)")
            connection.exec_driver_sql("CREATE TABLE hidevideo.worker_model_inventory "
                "(worker_id TEXT, model_key TEXT, release_id TEXT, state TEXT, worker_class TEXT, last_heartbeat DATETIME)")
            heartbeat = now - timedelta(seconds=301 if stale else 0)
            for worker, capability in (("incompatible", "ocr_processor"),
                                       ("capable", "ocr_processor"), ("capable", "face_processor")):
                connection.exec_driver_sql("INSERT INTO hidevideo.worker_model_inventory VALUES (?, ?, ?, 'ready', ?, ?)",
                    (worker, capability, "a" if retired else "b", worker_class,
                     heartbeat.replace(tzinfo=None).isoformat(sep=" ")))
            for index, required in ((1, ["ocr_processor", "face_processor"]), (2, [])):
                connection.execute(insert(fixture_jobs).values(
                    id=UUID(int=index).hex, upload_id=UUID(int=10).hex, owner_id=UUID(int=20).hex,
                    state="pending", module_id="hide_video_7", attempt_count=0, max_attempts=3,
                    priority=0, queue_sequence=index, progress_percent=0, created_at=now,
                    config={"hide_mode": "hide_video_7", "_required_model_capabilities": required},
                ))

    @contextmanager
    def get_session(self):
        with self.engine.begin() as connection:
            yield connection


def test_repository_only_complete_worker_claims_required_job_and_base_is_not_starved():
    repository = PostgresJobRepository(QueueDatabase())
    base = repository.claim_next("incompatible", 60, ("hide_video_7",), "cpu-video")
    assert base.job_id == str(UUID(int=2))
    required = repository.claim_next("capable", 60, ("hide_video_7",), "cpu-video")
    assert required.job_id == str(UUID(int=1))


@pytest.mark.parametrize("kwargs", [{"stale": True}, {"retired": True}, {"worker_class": "model-lab"}])
def test_stale_retired_or_wrong_class_inventory_cannot_qualify_claim(kwargs):
    repository = PostgresJobRepository(QueueDatabase(**kwargs))
    assert repository.claim_next("capable", 60, ("hide_video_7",), "cpu-video").job_id == str(UUID(int=2))
    assert repository.claim_next("capable", 60, ("hide_video_7",), "cpu-video") is None


def test_real_runner_leaves_required_job_for_capable_worker(tmp_path):
    database = QueueDatabase()
    with database.engine.begin() as connection:
        connection.exec_driver_sql("DELETE FROM hidevideo.jobs WHERE queue_sequence = 2")
    repository = PostgresJobRepository(database)
    runner = WorkerRunner(worker_id="incompatible", worker_class="cpu-video",
        allowed_modules=("hide_video_7",), job_repository=repository,
        upload_repository=object(), object_store=object(), pipeline=lambda *_: pytest.fail("pipeline ran"),
        workspace_root=tmp_path)
    assert runner.run_once() is False
    assert repository.claim_next("capable", 60, ("hide_video_7",), "cpu-video").job_id == str(UUID(int=1))
