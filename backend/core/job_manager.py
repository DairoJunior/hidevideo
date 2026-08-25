"""Job lifecycle management."""

import logging
import time
import uuid
from typing import Any, Dict, List, Optional

from engine.jobs import Job, JobProgress, JobStatus  # noqa: F401 (re-exported)
from engine.pipeline.orchestrator import ProgressSink

logger = logging.getLogger(__name__)


class JobManagerSink(ProgressSink):
    """Adapts the engine's ``ProgressSink`` protocol to the legacy, DB-backed
    global ``job_manager``. Used by the CLI and the in-process/desktop caller,
    which want ``run_pipeline`` to keep writing through ``job_manager`` exactly
    as it always has — everyone else (a distributed worker, a one-off script)
    passes its own sink or the engine's no-op default.
    """

    # HV5 gates its own job_manager writes on a boolean rather than routing
    # them through a sink (its pipeline predates the extraction on this branch).
    # This is what lets the orchestrator answer "is lifecycle being recorded?"
    # without knowing which sink it holds.
    manages_job_lifecycle = True

    def progress(self, job_id, percent, stage):
        job_manager.update_progress(job_id, percent=percent, stage=stage)

    def completed(self, job_id, results):
        job_manager.mark_completed(job_id, results)

    def failed(self, job_id, error_message):
        job_manager.mark_failed(job_id, error_message)


class JobManager:
    """Job lifecycle facade backed by a durable repository."""

    def __init__(self, repository=None):
        self._repository = repository

    @property
    def repository(self):
        if self._repository is None:
            from backend.persistence.database import get_database
            from backend.storage.job_repository import PostgresJobRepository
            self._repository = PostgresJobRepository(get_database())
        return self._repository

    def create_job(
        self,
        video_id: str,
        config: Dict[str, Any],
        owner_id: Optional[str] = None,
    ) -> Job:
        job_id = str(uuid.uuid4())
        config = dict(config)
        config.setdefault("schema_version", 1)
        job = Job(
            job_id=job_id, video_id=video_id, config=config, owner_id=owner_id
        )
        self.repository.create(job)
        logger.info(f"Created job {job_id} for video {video_id}")
        return job

    def get_job(self, job_id: str) -> Optional[Job]:
        return self.repository.get(job_id)

    def update_progress(
        self,
        job_id: str,
        percent: float,
        stage: str = "",
        frame_current: int = 0,
        frame_total: int = 0,
        message: str = "",
    ):
        job = self.get_job(job_id)
        if job:
            job.progress = JobProgress(
                percent=percent,
                stage=stage,
                frame_current=frame_current,
                frame_total=frame_total,
                message=message,
            )
            self.repository.save(job)

    def mark_processing(self, job_id: str):
        job = self.get_job(job_id)
        if job:
            job.status = JobStatus.PROCESSING
            self.repository.save(job)

    def mark_completed(self, job_id: str, results: Dict[str, Any]):
        job = self.get_job(job_id)
        if job:
            job.status = JobStatus.COMPLETED
            job.results = results
            job.completed_at = time.time()
            logger.info(f"Job {job_id} completed")
            self.repository.save(job)

    def mark_failed(self, job_id: str, error: str):
        job = self.get_job(job_id)
        if job:
            job.status = JobStatus.FAILED
            job.error = error
            job.completed_at = time.time()
            logger.error(f"Job {job_id} failed: {error}")
            self.repository.save(job)

    def mark_blocked(self, job_id: str, reason_code: str):
        """Persist a policy block using a stable, non-sensitive reason code."""
        job = self.get_job(job_id)
        if job:
            job.status = JobStatus.BLOCKED
            job.error = reason_code
            job.completed_at = time.time()
            self.repository.save(job)

    def list_jobs(self) -> List[Job]:
        return self.repository.list()

    def interrupt_stale_jobs(self) -> int:
        """Conservatively stop jobs whose worker disappeared on restart."""
        return self.repository.interrupt_stale()

    def delete_job(self, job_id: str) -> bool:
        """Remove a single job from memory and delete its files.

        Returns True if the job existed and was removed.
        """
        job = self.get_job(job_id)
        if not job:
            return False
        from backend.storage.file_store import file_store
        import shutil
        if job.result_object_key and file_store.object_store is not None:
            file_store.object_store.delete(job.result_object_key)
        if job.job_dir.exists():
            shutil.rmtree(job.job_dir, ignore_errors=True)
        self.repository.delete(job_id)
        logger.info(f"Deleted job {job_id}")
        return True

    def cleanup_old_jobs(self, max_age_sec: int = 3600) -> int:
        """Remove finished jobs (and their uploads) older than max_age_sec.

        Also deletes the associated uploaded video so old uploads do not pile
        up on disk. Returns the number of jobs removed.
        """
        now = time.time()
        to_remove = [
            job.job_id for job in self.list_jobs()
            if job.completed_at and (now - job.completed_at) > max_age_sec
        ]
        # Import here to avoid a module-level dependency cycle.
        from backend.storage.file_store import file_store
        import shutil

        for jid in to_remove:
            job = self.get_job(jid)
            if not job:
                continue
            try:
                if job.result_object_key and file_store.object_store is not None:
                    file_store.object_store.delete(job.result_object_key)
            except Exception as exc:
                logger.warning("Unable to delete expired R2 result %s: %s", jid, exc)
                continue
            if job.job_dir.exists():
                shutil.rmtree(job.job_dir, ignore_errors=True)
            # Remove the source upload too (best-effort).
            try:
                file_store.delete_file(job.video_id)
            except Exception:
                pass
            logger.info(f"Cleaned up job {jid}")
            self.repository.delete(jid)
        return len(to_remove)


# Global singleton
job_manager = JobManager()
