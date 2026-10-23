"""Job lifecycle management."""

import logging
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config import JOBS_DIR

logger = logging.getLogger(__name__)


class JobStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    INTERRUPTED = "interrupted"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    BLOCKED = "blocked"


@dataclass
class JobProgress:
    percent: float = 0.0
    stage: str = ""
    frame_current: int = 0
    frame_total: int = 0
    message: str = ""


@dataclass(frozen=True)
class JobArtifact:
    job_id: str
    artifact_id: str
    kind: str
    filename: str
    relative_path: Optional[str] = None
    object_key: Optional[str] = None
    storage_backend: Optional[str] = None
    byte_size: int = 0
    checksum: Optional[str] = None
    state: str = "available"
    created_at: Optional[float] = None
    expires_at: Optional[float] = None


@dataclass
class Job:
    job_id: str
    video_id: str
    # Id of the user who created the job. Used to enforce per-user access so
    # one authenticated user cannot read another user's results/videos (IDOR).
    owner_id: Optional[str] = None
    status: JobStatus = JobStatus.PENDING
    progress: JobProgress = field(default_factory=JobProgress)
    config: Dict[str, Any] = field(default_factory=dict)
    results: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    created_at: float = field(default_factory=time.time)
    completed_at: Optional[float] = None
    workspace_root: Optional[Path] = field(default=None, repr=False, compare=False)
    result_object_key: Optional[str] = field(default=None, repr=False, compare=False)
    result_storage_backend: Optional[str] = field(default=None, repr=False, compare=False)
    attempt_count: int = field(default=0, repr=False, compare=False)
    runpod_attempt_id: Optional[str] = field(default=None, repr=False, compare=False)
    runpod_request_id: Optional[str] = field(default=None, repr=False, compare=False)

    @property
    def job_dir(self) -> Path:
        path = (self.workspace_root or JOBS_DIR) / self.job_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def original_frames_dir(self) -> Path:
        path = self.job_dir / "original_frames"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def perturbed_frames_dir(self) -> Path:
        path = self.job_dir / "perturbed_frames"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def output_video_path(self) -> Path:
        return self.job_dir / "output.mp4"

    @property
    def output_image_path(self) -> Path:
        return self.job_dir / "output.png"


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
        stored = self.repository.create(job) or job
        stored.idempotency_reused = stored.job_id != job_id
        logger.info(
            "%s job %s for video %s",
            "Reused" if stored.idempotency_reused else "Created",
            stored.job_id,
            video_id,
        )
        return stored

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
        if job and job.status != JobStatus.INTERRUPTED:
            job.status = JobStatus.COMPLETED
            job.results = results
            job.completed_at = time.time()
            logger.info(f"Job {job_id} completed")
            self.repository.save(job)

    def register_artifacts(self, job_id: str, artifacts: List[Dict[str, Any]]) -> int:
        """Persist local artifact metadata before completing the owning job."""
        if not artifacts:
            return 0
        return self.repository.upsert_artifacts(job_id, artifacts)

    def get_artifact(self, job_id: str, artifact_id: str) -> Optional[JobArtifact]:
        if not hasattr(self.repository, "get_artifact"):
            return None
        return self.repository.get_artifact(job_id, artifact_id)

    def list_artifacts(self, job_id: str) -> List[JobArtifact]:
        if not hasattr(self.repository, "list_artifacts"):
            return []
        return self.repository.list_artifacts(job_id)

    def mark_failed(self, job_id: str, error: str):
        job = self.get_job(job_id)
        if job and job.status != JobStatus.INTERRUPTED:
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
        if file_store.object_store is not None:
            object_keys = [job.result_object_key] if job.result_object_key else []
            object_keys.extend(
                artifact.object_key
                for artifact in self.list_artifacts(job_id)
                if artifact.object_key
            )
            for object_key in dict.fromkeys(object_keys):
                file_store.object_store.delete(object_key)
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
        secondary_candidates = set()

        for jid in to_remove:
            job = self.get_job(jid)
            if not job:
                continue
            try:
                if file_store.object_store is not None:
                    object_keys = [job.result_object_key] if job.result_object_key else []
                    object_keys.extend(
                        artifact.object_key
                        for artifact in self.list_artifacts(jid)
                        if artifact.object_key
                    )
                    for object_key in dict.fromkeys(object_keys):
                        file_store.object_store.delete(object_key)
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
            secondary_id = str(job.config.get("hv7_audio_upload_id") or "")
            if secondary_id:
                secondary_candidates.add(secondary_id)
            logger.info(f"Cleaned up job {jid}")
            self.repository.delete(jid)

        # An MP3 may be shared by every video in a batch. Delete it only after
        # the last job that references it has itself been removed. Re-reading
        # the repository also preserves the file when an expired job could not
        # be cleaned because its remote result deletion failed above.
        remaining_secondary_ids = {
            str(job.config.get("hv7_audio_upload_id"))
            for job in self.list_jobs()
            if job.config.get("hv7_audio_upload_id")
        }
        for upload_id in secondary_candidates - remaining_secondary_ids:
            try:
                file_store.delete_file(upload_id)
            except Exception:
                logger.warning("Unable to delete unreferenced HV7 audio %s", upload_id)
        return len(to_remove)


# Global singleton
job_manager = JobManager()
