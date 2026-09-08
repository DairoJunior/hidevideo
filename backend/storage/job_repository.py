"""PostgreSQL job, progress, event, and result persistence."""

import os
import time
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from backend.core.job_manager import Job, JobProgress, JobStatus
from backend.persistence.models import job_events, job_results, jobs
from backend.workers.lease import (
    claim_candidate_query,
    complete_owned_statement,
    renew_lease_statement,
    requeue_expired_statement,
    update_progress_statement,
)
from backend.config import (
    MAX_ACTIVE_JOBS_PER_USER,
    MAX_PENDING_JOBS_GLOBAL,
    get_object_storage_backend,
)


class JobQueueFull(RuntimeError):
    pass


# The states in which a job still owns resources: it counts against quotas, it
# blocks a second job on the same upload, it stops that upload being deleted,
# and a restart has to account for it.
#
# One tuple rather than a literal repeated per call site — the list gained
# 'queued' in migration 0009, and a site that had been missed would have let a
# user exceed their quota or delete an upload out from under a running job.
ACTIVE_JOB_STATES = (
    JobStatus.PENDING.value,
    JobStatus.QUEUED.value,
    JobStatus.PROCESSING.value,
)

# The states a job stops moving from. 'blocked' is HV5's policy refusal —
# terminal like a failure, but a decision rather than a fault.
TERMINAL_JOB_STATUSES = frozenset({
    JobStatus.COMPLETED,
    JobStatus.FAILED,
    JobStatus.BLOCKED,
})


def _timestamp(value):
    return value.timestamp() if value else None


# What `save()` stamps on a job it moves to `processing`.
#
# This path is the in-process one — the CLI and the desktop bundle, which run
# the pipeline in the same process that owns the job. A distributed worker never
# reaches it: since `8e892e9` those go through the lease-guarded statements in
# `backend/workers/lease.py` and write their real claimed id.
#
# It used to stamp `"gpu-primary"` unconditionally, which was issue "c" on the
# original risk list. That is not a neutral placeholder: it names a worker that
# is not running the job, and the admin queue view reads this column, so a
# desktop run showed up as the GPU box being busy. `HIDEVIDEO_WORKER_ID` is the
# same override the Beam handlers honour.
DEFAULT_INPROCESS_WORKER_ID = "in-process"


class PostgresJobRepository:
    def __init__(self, database, retention_hours=24, worker_id=None):
        self.database = database
        self.retention = timedelta(hours=retention_hours)
        self.worker_id = (
            worker_id
            or os.environ.get("HIDEVIDEO_WORKER_ID")
            or DEFAULT_INPROCESS_WORKER_ID
        )

    def _load(self, row):
        if not row:
            return None
        result_payload = row.get("result_payload")
        results = dict(result_payload or {})
        results.pop("schema_version", None)
        return Job(
            job_id=str(row["id"]), video_id=str(row["upload_id"]), owner_id=str(row["owner_id"]),
            status=JobStatus(row["state"]),
            progress=JobProgress(
                percent=float(row["progress_percent"]), stage=row["stage"] or "",
                frame_current=row["processed_frames"] or 0, frame_total=row["total_frames"] or 0,
                message=row["message"] or "",
            ),
            config=dict(row["config"]), results=results or None, error=row["error_summary"],
            created_at=_timestamp(row["created_at"]), completed_at=_timestamp(row["completed_at"]),
            result_object_key=row.get("result_object_key"),
            result_storage_backend=row.get("result_storage_backend"),
            attempt_count=int(row.get("attempt_count") or 0),
        )

    def _select(self):
        return select(
            jobs,
            job_results.c.payload.label("result_payload"),
            job_results.c.object_key.label("result_object_key"),
            job_results.c.storage_backend.label("result_storage_backend"),
        ).outerjoin(
            job_results, job_results.c.job_id == jobs.c.id
        )

    def create(self, job):
        now = datetime.now(timezone.utc)
        with self.database.get_session() as session:
            session.execute(select(func.pg_advisory_xact_lock(884211)))
            active_states = ACTIVE_JOB_STATES
            owner_active = session.execute(select(func.count()).select_from(jobs).where(
                jobs.c.owner_id == uuid.UUID(job.owner_id), jobs.c.state.in_(active_states)
            )).scalar_one()
            total_active = session.execute(select(func.count()).select_from(jobs).where(
                jobs.c.state.in_(active_states)
            )).scalar_one()
            duplicate = session.execute(select(jobs.c.id).where(
                jobs.c.owner_id == uuid.UUID(job.owner_id),
                jobs.c.upload_id == uuid.UUID(job.video_id),
                jobs.c.state.in_(active_states),
            ).limit(1)).first()
            if duplicate:
                raise JobQueueFull("This upload already has an active job")
            if owner_active >= MAX_ACTIVE_JOBS_PER_USER:
                raise JobQueueFull("Too many active jobs for this account")
            if total_active >= MAX_PENDING_JOBS_GLOBAL:
                raise JobQueueFull("Processing queue is temporarily full")
            session.execute(insert(jobs).values(
                id=uuid.UUID(job.job_id), owner_id=uuid.UUID(job.owner_id),
                upload_id=uuid.UUID(job.video_id), module_id=job.config.get("hide_mode", "unknown"),
                state=job.status.value, priority=0, queue_sequence=time.time_ns(),
                progress_percent=0, config=job.config, queued_at=now, created_at=now, updated_at=now,
            ))
            session.execute(insert(job_events).values(
                job_id=uuid.UUID(job.job_id), event_type="created",
                payload={"schema_version": 1, "state": job.status.value}, created_at=now,
            ))
        return job

    def get(self, job_id):
        with self.database.get_session() as session:
            row = session.execute(self._select().where(
                jobs.c.id == uuid.UUID(job_id)
            )).mappings().first()
            return self._load(row)

    def list(self):
        with self.database.get_session() as session:
            rows = session.execute(self._select().order_by(jobs.c.created_at)).mappings().all()
            return [self._load(row) for row in rows]

    def save(self, job):
        now = datetime.now(timezone.utc)
        job_uuid = uuid.UUID(job.job_id)
        values = {
            "state": job.status.value, "progress_percent": int(max(0, min(100, job.progress.percent))),
            "stage": job.progress.stage, "processed_frames": job.progress.frame_current,
            "total_frames": job.progress.frame_total, "message": job.progress.message,
            "error_summary": job.error, "updated_at": now,
        }
        if job.status in TERMINAL_JOB_STATUSES:
            values.update(completed_at=now, lease_expires_at=None)
        with self.database.get_session() as session:
            previous = session.execute(select(
                jobs.c.state, jobs.c.progress_percent, jobs.c.started_at
            ).where(jobs.c.id == job_uuid)).mappings().one()
            if job.status == JobStatus.PROCESSING:
                values.update(worker_id=self.worker_id, lease_expires_at=now + timedelta(minutes=5))
                if previous["started_at"] is None:
                    values["started_at"] = now
            session.execute(update(jobs).where(jobs.c.id == job_uuid).values(**values))
            if job.results is not None:
                payload = dict(job.results)
                payload.setdefault("schema_version", 1)
                statement = pg_insert(job_results).values(
                    job_id=job_uuid, payload=payload,
                    artifact_state="available", created_at=now, expires_at=now + self.retention,
                ).on_conflict_do_update(
                    index_elements=[job_results.c.job_id],
                    set_={"payload": payload, "artifact_state": "available", "expires_at": now + self.retention},
                )
                session.execute(statement)
            state_changed = previous["state"] != job.status.value
            crossed_milestone = (
                values["progress_percent"] // 10
                != int(previous["progress_percent"] or 0) // 10
            )
            if state_changed or crossed_milestone:
                session.execute(insert(job_events).values(
                    job_id=job_uuid, event_type=job.status.value,
                    payload={"schema_version": 1, "progress": values["progress_percent"]}, created_at=now,
                ))

    def interrupt_stale(self):
        """Mark non-terminal work interrupted instead of silently replaying it."""
        now = datetime.now(timezone.utc)
        with self.database.get_session() as session:
            stale_ids = session.execute(select(jobs.c.id).where(
                jobs.c.state.in_(ACTIVE_JOB_STATES)
            )).scalars().all()
            if not stale_ids:
                return 0
            session.execute(update(jobs).where(jobs.c.id.in_(stale_ids)).values(
                state=JobStatus.INTERRUPTED.value, interrupted_at=now,
                lease_expires_at=None, worker_id=None, updated_at=now,
                message="Processamento interrompido por reinício seguro do servidor.",
            ))
            session.execute(insert(job_events), [{
                "job_id": job_id, "event_type": JobStatus.INTERRUPTED.value,
                "payload": {"schema_version": 1, "reason": "server_restart"},
                "created_at": now,
            } for job_id in stale_ids])
            return len(stale_ids)

    def claim_next(self, worker_id: str, lease_seconds: int):
        if not worker_id.strip() or lease_seconds <= 0:
            raise ValueError("worker_id and a positive lease_seconds are required")
        now = datetime.now(timezone.utc)
        with self.database.get_session() as session:
            candidate = session.execute(claim_candidate_query()).mappings().first()
            if candidate is None:
                return None
            row = session.execute(
                update(jobs).where(
                    jobs.c.id == candidate["id"], jobs.c.state == "pending"
                ).values(
                    state="processing", worker_id=worker_id,
                    lease_expires_at=now + timedelta(seconds=lease_seconds),
                    started_at=func.coalesce(jobs.c.started_at, now), updated_at=now,
                ).returning(jobs)
            ).mappings().one()
            record = dict(row)
            record["result_payload"] = None
            return self._load(record)

    def update_progress(self, job_id: str, worker_id: str, percent: float, stage: str = "", message: str = None) -> bool:
        """Write intermediate progress for a job a worker currently owns.

        Returns True if the write landed (the worker still holds an unexpired
        lease), False if the lease was lost — the caller should stop reporting
        progress for a job it no longer owns.
        """
        now = datetime.now(timezone.utc)
        with self.database.get_session() as session:
            result = session.execute(
                update_progress_statement(job_id, worker_id, now, percent, stage, message)
            )
            return result.rowcount == 1

    def renew_lease(self, job_id: str, worker_id: str, lease_seconds: int) -> bool:
        if lease_seconds <= 0:
            raise ValueError("lease_seconds must be positive")
        now = datetime.now(timezone.utc)
        with self.database.get_session() as session:
            result = session.execute(
                renew_lease_statement(job_id, worker_id, now, lease_seconds)
            )
            return result.rowcount == 1

    def complete_owned(
        self, job_id: str, worker_id: str, *, result_key=None,
        byte_size=None, checksum=None, payload=None,
    ) -> bool:
        now = datetime.now(timezone.utc)
        with self.database.get_session() as session:
            result = session.execute(complete_owned_statement(job_id, worker_id, now))
            if result.rowcount != 1:
                return False
            if result_key:
                result_payload = dict(payload or {})
                result_payload.setdefault("schema_version", 1)
                session.execute(pg_insert(job_results).values(
                    job_id=uuid.UUID(job_id), payload=result_payload,
                    object_key=result_key, storage_backend=get_object_storage_backend(),
                    byte_size=byte_size, checksum=checksum,
                    artifact_state="available", created_at=now,
                    expires_at=now + self.retention,
                ).on_conflict_do_update(
                    index_elements=[job_results.c.job_id],
                    set_={
                        "payload": result_payload, "object_key": result_key,
                        "storage_backend": get_object_storage_backend(), "byte_size": byte_size,
                        "checksum": checksum, "artifact_state": "available",
                        "expires_at": now + self.retention,
                    },
                ))
            return True

    def block_owned(self, job_id: str, worker_id: str, reason_code: str) -> bool:
        """Atomically finish a leased job without producing an artifact."""
        if reason_code != "content_policy_blocked":
            raise ValueError("Unsupported blocked reason")
        now = datetime.now(timezone.utc)
        job_uuid = uuid.UUID(job_id)
        with self.database.get_session() as session:
            result = session.execute(update(jobs).where(
                jobs.c.id == job_uuid,
                jobs.c.state == JobStatus.PROCESSING.value,
                jobs.c.worker_id == worker_id,
                jobs.c.lease_expires_at > now,
            ).values(
                state=JobStatus.BLOCKED.value,
                error_summary=reason_code,
                message="Conteúdo bloqueado pela política de segurança.",
                completed_at=now,
                lease_expires_at=None,
                worker_id=None,
                updated_at=now,
            ))
            if result.rowcount != 1:
                return False
            session.execute(insert(job_events).values(
                job_id=job_uuid,
                event_type=JobStatus.BLOCKED.value,
                payload={"schema_version": 1, "reason": reason_code},
                created_at=now,
            ))
            return True

    def requeue_expired(self, now=None) -> int:
        now = now or datetime.now(timezone.utc)
        with self.database.get_session() as session:
            result = session.execute(requeue_expired_statement(now))
            return result.rowcount

    def worker_status(self):
        with self.database.get_session() as session:
            pending = session.execute(select(func.count()).select_from(jobs).where(
                jobs.c.state == "pending"
            )).scalar_one()
            rows = session.execute(select(
                jobs.c.worker_id,
                func.count().label("active_jobs"),
                func.max(jobs.c.lease_expires_at).label("lease_expires_at"),
            ).where(
                jobs.c.state == "processing", jobs.c.worker_id.is_not(None),
            ).group_by(jobs.c.worker_id)).mappings().all()
            return {
                "pending_jobs": int(pending),
                "workers": [
                    {
                        "worker_id": row["worker_id"],
                        "active_jobs": int(row["active_jobs"]),
                        "lease_expires_at": row["lease_expires_at"].isoformat()
                        if row["lease_expires_at"] else None,
                    }
                    for row in rows
                ],
            }

    def delete(self, job_id):
        with self.database.get_session() as session:
            result = session.execute(update(jobs).where(jobs.c.id == uuid.UUID(job_id)).values(
                state="expired", updated_at=datetime.now(timezone.utc)
            ))
            session.execute(update(job_results).where(
                job_results.c.job_id == uuid.UUID(job_id)
            ).values(artifact_state="expired"))
            return result.rowcount == 1
