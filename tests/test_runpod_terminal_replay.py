"""Exercise bridge callbacks against an isolated, real PostgreSQL instance."""

import getpass
import json
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from contextlib import contextmanager
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from threading import Barrier, Event
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import Column, MetaData, Table, create_engine, select
from sqlalchemy.engine import URL

from backend.core.job_manager import Job, JobManager, JobStatus
from backend.persistence.models import jobs, job_results, job_events, job_artifacts
from backend.runpod.bridge import make_claim
from backend.storage.job_repository import PostgresJobRepository


@pytest.fixture(scope="module")
def bridge_database():
    initdb, pg_ctl = shutil.which("initdb"), shutil.which("pg_ctl")
    if not initdb or not pg_ctl:
        pytest.skip("PostgreSQL binaries are required for bridge concurrency tests")
    with tempfile.TemporaryDirectory(prefix="bridge-pg-", dir="/tmp") as directory:
        root = Path(directory)
        data = root / "data"
        subprocess.run([initdb, "-D", str(data), "--auth=trust", "--no-locale", "--encoding=UTF8"],
                       check=True, capture_output=True)
        subprocess.run([pg_ctl, "-D", str(data), "-l", str(root / "postgres.log"),
                        "-o", f"-F -k {root} -c listen_addresses=''", "-w", "start"],
                       check=True, capture_output=True)
        engine = create_engine(URL.create("postgresql+psycopg", username=getpass.getuser(),
                                          database="postgres", query={"host": str(root)}))
        try:
            metadata = MetaData(schema="hidevideo")
            # Preserve PostgreSQL column types/defaults and keys, without
            # unrelated owner/upload foreign keys in this isolated fixture.
            for original in (jobs, job_results, job_events, job_artifacts):
                Table(original.name, metadata, *[
                    Column(column.name, column.type, primary_key=column.primary_key,
                           nullable=column.nullable, server_default=column.server_default,
                           autoincrement=column.autoincrement)
                    for column in original.columns
                ])
            with engine.begin() as connection:
                connection.exec_driver_sql("CREATE SCHEMA hidevideo")
                metadata.create_all(connection)

            class Database:
                @contextmanager
                def get_session(self):
                    with engine.begin() as connection:
                        yield connection

            yield Database()
        finally:
            engine.dispose()
            subprocess.run([pg_ctl, "-D", str(data), "-m", "fast", "-w", "stop"],
                           check=True, capture_output=True)


@pytest.fixture
def bridge_job(bridge_database, tmp_path, monkeypatch):
    from backend.api import routes_runpod_bridge as bridge
    monkeypatch.setattr("backend.core.job_manager.JOBS_DIR", tmp_path)
    monkeypatch.setenv("RUNPOD_BRIDGE_SIGNING_SECRET", "server-only-secret")
    repository = PostgresJobRepository(bridge_database)
    manager = JobManager(repository)
    monkeypatch.setattr(bridge, "job_manager", manager)
    job = Job(job_id=str(uuid4()), video_id=str(uuid4()), owner_id=str(uuid4()),
              status=JobStatus.PROCESSING, config={"hide_mode": "hide_video_7"},
              runpod_attempt_id=str(uuid4()))
    repository.create(job)
    token = make_claim(
        "server-only-secret", job.job_id, "gpu-video", job.runpod_attempt_id,
    )
    return bridge, repository, job, token


def _complete(bridge, job, token, *, blocked=False):
    payload = {"terminal_state": "blocked"} if blocked else {"marker": "replacement"}
    return bridge.complete_job(job.job_id, UploadFile(filename="new.mp4", file=BytesIO(b"new")),
                               json.dumps(payload), "[]", [], token)


@pytest.mark.parametrize("status", [JobStatus.COMPLETED, JobStatus.BLOCKED, JobStatus.FAILED,
                                    JobStatus.CANCELLED, JobStatus.EXPIRED, JobStatus.INTERRUPTED])
@pytest.mark.parametrize("callback", ["complete", "blocked", "fail"])
def test_terminal_callbacks_preserve_state_results_error_and_output(bridge_job, status, callback):
    bridge, repository, job, token = bridge_job
    job.status, job.results, job.error = status, {"marker": "original"}, "original-error"
    repository.save(job)
    job.output_video_path.write_bytes(b"original")
    before = repository.get(job.job_id)
    if callback == "fail":
        response = bridge.fail_job(job.job_id, "late-error", token)
    else:
        response = _complete(bridge, job, token, blocked=callback == "blocked")
    after = repository.get(job.job_id)
    assert response["status"] == status.value
    assert (after.status, after.results, after.error, after.completed_at) == (
        before.status, before.results, before.error, before.completed_at)
    assert job.output_video_path.read_bytes() == b"original"


def test_duplicate_completion_does_not_replace_first_result_or_artifacts(bridge_job):
    bridge, repository, job, token = bridge_job
    manifest = [{"artifact_id": "var01", "filename": "approved.mp4"}]
    bridge.complete_job(job.job_id, UploadFile(filename="base", file=BytesIO(b"first-base")),
                        json.dumps({"marker": "first"}), json.dumps(manifest),
                        [UploadFile(filename="variation", file=BytesIO(b"first-variation"))], token)
    _complete(bridge, job, token)
    assert repository.get(job.job_id).results == {"marker": "first"}
    assert job.output_video_path.read_bytes() == b"first-base"
    assert (job.job_dir / "variations/var01.mp4").read_bytes() == b"first-variation"
    assert repository.get_artifact(job.job_id, "var01").byte_size == 15


@pytest.mark.parametrize("contender", ["fail", "claim"])
def test_finalization_serializes_other_callbacks_and_claims_in_postgres(bridge_job, contender):
    _bridge, repository, job, _token = bridge_job
    assert hasattr(repository, "finalize_bridge_job"), "transactional bridge finalization is missing"
    entered, release, started = Event(), Event(), Event()

    def publish(_job):
        entered.set()
        assert release.wait(5)
        return []

    def competing_request():
        started.set()
        if contender == "claim":
            claimed_job, won_claim = repository.claim_bridge_job(
                job.job_id, "gpu-video", attempt_id=job.runpod_attempt_id,
            )
            assert not won_claim
            return claimed_job.status.value
        return repository.finalize_bridge_job(
            job.job_id, JobStatus.FAILED,
            attempt_id=job.runpod_attempt_id, error="late",
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(
            repository.finalize_bridge_job, job.job_id, JobStatus.COMPLETED,
            attempt_id=job.runpod_attempt_id,
            payload={"winner": "complete"}, publish=publish,
        )
        try:
            assert entered.wait(5)
            second = executor.submit(competing_request)
            assert started.wait(5)
            with pytest.raises(TimeoutError):
                second.result(timeout=0.1)
        finally:
            release.set()
        assert first.result(timeout=5) == "completed"
        assert second.result(timeout=5) == "completed"
    assert repository.get(job.job_id).results == {"winner": "complete"}


def test_only_first_bridge_claim_can_start_processing_and_lease_covers_token(bridge_job):
    bridge, repository, job, token = bridge_job
    job.status = JobStatus.PENDING
    repository.save(job)
    response = bridge.claim_job(job.job_id, token)
    assert response["job_id"] == job.job_id
    with pytest.raises(HTTPException) as rejected:
        bridge.claim_job(job.job_id, token)
    assert (rejected.value.status_code, rejected.value.detail) == (409, "job_processing")
    with repository.database.get_session() as session:
        expires = session.execute(select(jobs.c.lease_expires_at).where(
            jobs.c.id == UUID(job.job_id))).scalar_one()
    assert 14390 <= (expires - datetime.now(timezone.utc)).total_seconds() <= 14400


def test_concurrent_pending_claims_have_exactly_one_winner(bridge_job):
    _bridge, repository, job, _token = bridge_job
    job.status = JobStatus.PENDING
    repository.save(job)
    ready = Barrier(2)

    def claim():
        ready.wait(timeout=5)
        return repository.claim_bridge_job(
            job.job_id, "gpu-video", attempt_id=job.runpod_attempt_id,
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(claim) for _ in range(2)]
        outcomes = [future.result(timeout=5) for future in futures]
    assert sorted(won_claim for _, won_claim in outcomes) == [False, True]
    assert all(claimed_job.status == JobStatus.PROCESSING for claimed_job, _ in outcomes)


def test_bridge_server_rejects_forged_credential_without_claiming(bridge_job):
    bridge, repository, job, token = bridge_job
    job.status = JobStatus.PENDING
    repository.save(job)
    with pytest.raises(HTTPException) as rejected:
        bridge.claim_job(job.job_id, token + "forged")
    assert rejected.value.status_code == 401
    assert repository.get(job.job_id).status == JobStatus.PENDING


@pytest.mark.parametrize("status", [JobStatus.PENDING, JobStatus.COMPLETED, JobStatus.BLOCKED,
                                    JobStatus.FAILED, JobStatus.CANCELLED, JobStatus.EXPIRED,
                                    JobStatus.INTERRUPTED])
@pytest.mark.parametrize("endpoint", ["input", "audio"])
def test_media_downloads_require_processing_state(bridge_job, tmp_path, monkeypatch, status, endpoint):
    bridge, repository, job, token = bridge_job
    job.status = status
    job.config["hv7_audio_upload_id"] = "audio"
    repository.save(job)
    source = tmp_path / "source.mp3"
    source.write_bytes(b"media")
    monkeypatch.setattr(bridge.file_store, "get_path", lambda _: source)
    monkeypatch.setattr(bridge.file_store, "get_file", lambda _: {
        "path": str(source), "owner_id": job.owner_id, "kind": "audio",
        "filename": "source.mp3", "state": "available",
    })
    download = bridge.download_input if endpoint == "input" else bridge.download_hv7_audio
    with pytest.raises(HTTPException) as rejected:
        download(job.job_id, token)
    assert rejected.value.status_code == 409
