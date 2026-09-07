"""The domain object a pipeline run operates on.

``Job``/``JobStatus``/``JobProgress`` used to live in ``backend/core/job_manager.py``
alongside the DB-backed ``JobManager`` lifecycle facade. They move here because
the engine (attacks/pipeline/models) only needs the plain data shape, not the
Postgres-backed control-plane logic — ``backend.core.job_manager`` re-exports
these three names unchanged so existing imports keep working.
"""

import os
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

_JOBS_DIR = Path(os.environ.get("ADVERSARIAL_VIDEO_JOBS_DIR", Path(__file__).parent / "jobs"))


class JobStatus(str, Enum):
    PENDING = "pending"
    # Handed to the task queue, waiting for a worker container. Written by the
    # Go control plane; the in-process and desktop paths go straight from
    # PENDING to PROCESSING and never see it. It exists here so a job the Go
    # side queued can still be read by this code — ``JobStatus(row["state"])``
    # raises on an unknown value.
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    # A job the content screening refused. Terminal like FAILED, but a policy
    # decision rather than a fault, so it carries a stable reason code instead
    # of a diagnostic.
    BLOCKED = "blocked"
    INTERRUPTED = "interrupted"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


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
    workspace_root: Optional[Path] = field(default=None, repr=False, compare=False)
    result_object_key: Optional[str] = field(default=None, repr=False, compare=False)
    result_storage_backend: Optional[str] = field(default=None, repr=False, compare=False)
    attempt_count: int = field(default=0, repr=False, compare=False)

    @property
    def job_dir(self) -> Path:
        path = (self.workspace_root or _JOBS_DIR) / self.job_id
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
