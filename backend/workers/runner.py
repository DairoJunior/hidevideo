"""Standalone single-job GPU worker using R2 files and PostgreSQL leases."""

import logging
import threading
import hashlib
from contextlib import contextmanager
from pathlib import Path

from backend.workers.workspace import job_workspace

logger = logging.getLogger(__name__)


class LeaseLost(RuntimeError):
    pass


class PostgresLeaseProgressSink:
    """Records pipeline progress ticks against the lease-guarded job row.

    Completion and failure are deliberately left as no-ops here: ``run_once``
    finalizes success itself (uploading the result to R2, then calling
    ``complete_owned`` with the object key/checksum/payload) and a raised
    exception is left to propagate to the caller (the lease will expire and
    the job gets requeued) — this sink's only job is to stop progress from
    being silently dropped, which is what ``manage_job_lifecycle=False`` used
    to do.
    """

    def __init__(self, job_repository, worker_id):
        self._jobs = job_repository
        self._worker_id = worker_id

    def progress(self, job_id, percent, stage):
        try:
            self._jobs.update_progress(job_id, self._worker_id, percent, stage=stage or "")
        except Exception:
            logger.exception("Failed to record progress for job %s", job_id)

    def completed(self, job_id, results):
        pass

    def failed(self, job_id, error_message):
        pass


@contextmanager
def _heartbeat(repository, job_id, worker_id, lease_seconds, interval):
    stopped = threading.Event()
    lost = threading.Event()

    def renew():
        while not stopped.wait(interval):
            if not repository.renew_lease(job_id, worker_id, lease_seconds):
                lost.set()
                return

    thread = threading.Thread(target=renew, name=f"lease-{job_id}", daemon=True)
    thread.start()
    try:
        yield lost
    finally:
        stopped.set()
        thread.join(timeout=max(1.0, interval * 2))


class WorkerRunner:
    def __init__(
        self, *, worker_id, job_repository, upload_repository, object_store,
        pipeline, workspace_root=Path("/var/lib/hidevideo/work"),
        empty_device_cache=None, lease_seconds=300, heartbeat_seconds=None,
        readiness=None,
    ):
        if not worker_id.strip():
            raise ValueError("worker_id is required")
        self.worker_id = worker_id
        self.jobs = job_repository
        self.uploads = upload_repository
        self.store = object_store
        self.pipeline = pipeline
        self.workspace_root = Path(workspace_root)
        self.empty_device_cache = empty_device_cache or (lambda: None)
        self.lease_seconds = lease_seconds
        self.heartbeat_seconds = heartbeat_seconds or max(1.0, lease_seconds / 3)
        self.readiness = readiness

    def run_once(self) -> bool:
        if self.readiness is not None and not self.readiness.ready:
            return False
        job = self.jobs.claim_next(self.worker_id, self.lease_seconds)
        if job is None:
            return False
        try:
            with job_workspace(self.workspace_root, job.job_id) as workspace:
                upload = self.uploads.get(job.video_id)
                if not upload or not upload.get("object_key"):
                    raise FileNotFoundError(f"Upload {job.video_id} has no shared object")
                source = workspace / "input"
                self.store.download_file(upload["object_key"], source)
                if not self.jobs.renew_lease(job.job_id, self.worker_id, self.lease_seconds):
                    raise LeaseLost(job.job_id)
                job.workspace_root = workspace
                with _heartbeat(
                    self.jobs, job.job_id, self.worker_id,
                    self.lease_seconds, self.heartbeat_seconds,
                ) as lease_lost:
                    pipeline_result = self.pipeline(job, source, workspace)
                if lease_lost.is_set():
                    raise LeaseLost(job.job_id)
                if isinstance(pipeline_result, dict):
                    payload = dict(pipeline_result)
                    if payload.get("terminal_state") == "blocked":
                        reason_code = payload.get("reason_code")
                        if reason_code != "content_policy_blocked":
                            raise ValueError("Invalid blocked pipeline result")
                        if not self.jobs.block_owned(
                            job.job_id, self.worker_id, reason_code
                        ):
                            raise LeaseLost(job.job_id)
                        return True
                    output_value = payload.pop("output_path", None)
                    if not output_value:
                        raise ValueError("Pipeline result is missing output_path")
                    output = Path(output_value)
                else:
                    output = Path(pipeline_result)
                    payload = {}
                payload.setdefault("schema_version", 1)
                if not output.is_file():
                    raise FileNotFoundError(output)
                suffix = output.suffix or ".bin"
                result_key = (
                    f"results/{job.owner_id}/{job.job_id}/"
                    f"attempt-{job.attempt_count}/output{suffix}"
                )
                self.store.put_file(result_key, output)
                digest = hashlib.sha256()
                with output.open("rb") as result_file:
                    for chunk in iter(lambda: result_file.read(1024 * 1024), b""):
                        digest.update(chunk)
                if not self.jobs.complete_owned(
                    job.job_id, self.worker_id, result_key=result_key,
                    byte_size=output.stat().st_size, checksum=digest.hexdigest(),
                    payload=payload,
                ):
                    self.store.delete(result_key)
                    raise LeaseLost(job.job_id)
                return True
        finally:
            self.empty_device_cache()


def _configure_worker_environment(device_index):
    import os
    os.environ["CUDA_VISIBLE_DEVICES"] = str(device_index)
    from engine.core.model_paths import configure_model_environment
    configure_model_environment()


def _run_job_pipeline(job, source, workspace, pipeline_runner=None, progress_sink=None):
    if pipeline_runner is None:
        from engine.pipeline.orchestrator import run_pipeline
        pipeline_runner = run_pipeline
    result = pipeline_runner(job, str(source), progress_sink=progress_sink)
    # HV5's content screening refuses some media outright. That is a terminal
    # decision the pipeline has already recorded, so the runner must not go on
    # to treat it as a completion and upload a result that does not exist.
    if result.get("terminal_state") == "blocked":
        return result
    if not result.get("output_path"):
        result = dict(result)
        result["output_path"] = str(
            job.output_image_path
            if job.config.get("hide_mode", "").startswith("hide_image")
            else job.output_video_path
        )
    return result


def run_worker(worker_id, device_index, stop_event):
    """Run one bounded job at a time until systemd requests shutdown."""
    _configure_worker_environment(device_index)

    from engine.core.device import empty_cache
    from backend.persistence.database import get_database
    from backend.storage.job_repository import PostgresJobRepository
    from engine.storage.object_store import ObjectStore
    from backend.storage.upload_repository import UploadRepository
    from backend.models.artifact_repository import PostgresModelRepository
    from engine.models.worker_readiness import prepare_worker_models

    database = get_database()
    job_repository = PostgresJobRepository(database)
    progress_sink = PostgresLeaseProgressSink(job_repository, worker_id)

    def pipeline(job, source, workspace):
        return _run_job_pipeline(job, source, workspace, progress_sink=progress_sink)

    store = ObjectStore.from_environment()
    readiness = prepare_worker_models(
        worker_id=worker_id,
        object_store=store,
        model_repository=PostgresModelRepository(database),
    )
    if not readiness.ready:
        logger.error("Worker model preparation blocked: %s", readiness.errors)
        return
    runner = WorkerRunner(
        worker_id=worker_id,
        job_repository=job_repository,
        upload_repository=UploadRepository(database),
        object_store=store,
        pipeline=pipeline,
        empty_device_cache=empty_cache,
        readiness=readiness,
    )
    while not stop_event.is_set():
        try:
            worked = runner.run_once()
        except Exception:
            logger.exception("Worker job failed")
            worked = True
        if not worked:
            stop_event.wait(2)
