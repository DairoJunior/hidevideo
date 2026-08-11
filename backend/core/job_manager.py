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


@dataclass
class JobProgress:
    percent: float = 0.0
    stage: str = ""
    frame_current: int = 0
    frame_total: int = 0
    message: str = ""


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

    @property
    def job_dir(self) -> Path:
        path = JOBS_DIR / self.job_id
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
    """In-memory job store."""

    def __init__(self):
        self._jobs: Dict[str, Job] = {}

    def create_job(
        self,
        video_id: str,
        config: Dict[str, Any],
        owner_id: Optional[str] = None,
    ) -> Job:
        job_id = str(uuid.uuid4())[:8]
        job = Job(
            job_id=job_id, video_id=video_id, config=config, owner_id=owner_id
        )
        self._jobs[job_id] = job
        logger.info(f"Created job {job_id} for video {video_id}")
        return job

    def get_job(self, job_id: str) -> Optional[Job]:
        return self._jobs.get(job_id)

    def update_progress(
        self,
        job_id: str,
        percent: float,
        stage: str = "",
        frame_current: int = 0,
        frame_total: int = 0,
        message: str = "",
    ):
        job = self._jobs.get(job_id)
        if job:
            job.progress = JobProgress(
                percent=percent,
                stage=stage,
                frame_current=frame_current,
                frame_total=frame_total,
                message=message,
            )

    def mark_processing(self, job_id: str):
        job = self._jobs.get(job_id)
        if job:
            job.status = JobStatus.PROCESSING

    def mark_completed(self, job_id: str, results: Dict[str, Any]):
        job = self._jobs.get(job_id)
        if job:
            job.status = JobStatus.COMPLETED
            job.results = results
            job.completed_at = time.time()
            logger.info(f"Job {job_id} completed")

    def mark_failed(self, job_id: str, error: str):
        job = self._jobs.get(job_id)
        if job:
            job.status = JobStatus.FAILED
            job.error = error
            job.completed_at = time.time()
            logger.error(f"Job {job_id} failed: {error}")

    def list_jobs(self) -> List[Job]:
        return list(self._jobs.values())

    def delete_job(self, job_id: str) -> bool:
        """Remove a single job from memory and delete its files.

        Returns True if the job existed and was removed.
        """
        job = self._jobs.pop(job_id, None)
        if not job:
            return False
        import shutil
        if job.job_dir.exists():
            shutil.rmtree(job.job_dir, ignore_errors=True)
        logger.info(f"Deleted job {job_id}")
        return True

    def cleanup_old_jobs(self, max_age_sec: int = 3600) -> int:
        """Remove finished jobs (and their uploads) older than max_age_sec.

        Also deletes the associated uploaded video so old uploads do not pile
        up on disk. Returns the number of jobs removed.
        """
        now = time.time()
        to_remove = [
            jid for jid, job in self._jobs.items()
            if job.completed_at and (now - job.completed_at) > max_age_sec
        ]
        # Import here to avoid a module-level dependency cycle.
        from backend.storage.file_store import file_store
        import shutil

        for jid in to_remove:
            job = self._jobs.pop(jid)
            if job.job_dir.exists():
                shutil.rmtree(job.job_dir, ignore_errors=True)
            # Remove the source upload too (best-effort).
            try:
                file_store.delete_file(job.video_id)
            except Exception:
                pass
            logger.info(f"Cleaned up job {jid}")
        return len(to_remove)


# Global singleton
job_manager = JobManager()
