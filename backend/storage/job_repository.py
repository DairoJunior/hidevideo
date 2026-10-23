"""PostgreSQL job, progress, event, and result persistence."""

import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import PurePosixPath

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from backend.core.job_manager import Job, JobArtifact, JobProgress, JobStatus
from backend.persistence.models import job_artifacts, job_events, job_results, jobs
from backend.persistence.models import model_releases, worker_model_inventory
from backend.models.artifact_repository import CAPABILITY_HEARTBEAT_MAX_AGE_SECONDS
from backend.models.capability_catalog import CAPABILITIES, required_processor_capabilities
from backend.workers.lease import (
    claim_candidate_query,
    complete_owned_statement,
    renew_lease_statement,
    requeue_expired_statement,
)
from backend.config import (
    MAX_ACTIVE_JOBS_PER_USER,
    MAX_PENDING_JOBS_GLOBAL,
    get_object_storage_backend,
)


class JobQueueFull(RuntimeError):
    pass


TERMINAL_JOB_STATUSES = frozenset({
    JobStatus.COMPLETED,
    JobStatus.FAILED,
    JobStatus.BLOCKED,
})


def _timestamp(value):
    return value.timestamp() if value else None


class PostgresJobRepository:
    def __init__(self, database, retention_hours=24):
        self.database = database
        self.retention = timedelta(hours=retention_hours)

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
            runpod_attempt_id=(
                str(row["runpod_attempt_id"]) if row.get("runpod_attempt_id") else None
            ),
            runpod_request_id=row.get("runpod_request_id"),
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

    @staticmethod
    def _normalize_relative_path(value):
        if value is None:
            return None
        raw = str(value)
        if not raw or "\\" in raw:
            raise ValueError("artifact relative_path must be normalized")
        path = PurePosixPath(raw)
        if path.is_absolute() or ".." in path.parts or path.as_posix() != raw:
            raise ValueError("artifact relative_path must stay below the job workspace")
        return raw

    def _artifact_values(self, job_id, artifact, now):
        state = artifact.get("state", "available")
        if state not in {"available", "expired", "deleted", "missing"}:
            raise ValueError("invalid artifact state")
        byte_size = int(artifact.get("byte_size", 0))
        if byte_size < 0:
            raise ValueError("artifact byte_size must be non-negative")
        return {
            "job_id": uuid.UUID(job_id),
            "artifact_id": str(artifact["artifact_id"]),
            "kind": str(artifact["kind"]),
            "filename": str(artifact["filename"]),
            "relative_path": self._normalize_relative_path(artifact.get("relative_path")),
            "object_key": artifact.get("object_key"),
            "storage_backend": artifact.get("storage_backend") or get_object_storage_backend(),
            "byte_size": byte_size,
            "checksum": artifact.get("checksum"),
            "state": state,
            "created_at": artifact.get("created_at") or now,
            "expires_at": artifact.get("expires_at") or now + self.retention,
        }

    @staticmethod
    def _artifact_upsert(values):
        mutable = {
            key: values[key]
            for key in (
                "kind", "filename", "relative_path", "object_key", "storage_backend",
                "byte_size", "checksum", "state", "expires_at",
            )
        }
        return pg_insert(job_artifacts).values(**values).on_conflict_do_update(
            index_elements=[job_artifacts.c.job_id, job_artifacts.c.artifact_id],
            set_=mutable,
        )

    @staticmethod
    def _load_artifact(row):
        if not row:
            return None
        return JobArtifact(
            job_id=str(row["job_id"]),
            artifact_id=row["artifact_id"],
            kind=row["kind"],
            filename=row["filename"],
            relative_path=row.get("relative_path"),
            object_key=row.get("object_key"),
            storage_backend=row.get("storage_backend"),
            byte_size=int(row.get("byte_size") or 0),
            checksum=row.get("checksum"),
            state=row["state"],
            created_at=_timestamp(row.get("created_at")),
            expires_at=_timestamp(row.get("expires_at")),
        )

    def upsert_artifacts(self, job_id, artifacts):
        now = datetime.now(timezone.utc)
        values = [self._artifact_values(job_id, artifact, now) for artifact in artifacts]
        with self.database.get_session() as session:
            for item in values:
                session.execute(self._artifact_upsert(item))
        return len(values)

    def get_artifact(self, job_id, artifact_id):
        with self.database.get_session() as session:
            row = session.execute(select(job_artifacts).where(
                job_artifacts.c.job_id == uuid.UUID(job_id),
                job_artifacts.c.artifact_id == artifact_id,
            )).mappings().first()
            return self._load_artifact(row)

    def list_artifacts(self, job_id):
        with self.database.get_session() as session:
            rows = session.execute(select(job_artifacts).where(
                job_artifacts.c.job_id == uuid.UUID(job_id)
            ).order_by(job_artifacts.c.created_at, job_artifacts.c.artifact_id)).mappings().all()
            return [self._load_artifact(row) for row in rows]

    def create(self, job):
        now = datetime.now(timezone.utc)
        with self.database.get_session() as session:
            session.execute(select(func.pg_advisory_xact_lock(884211)))
            idempotency_key = job.config.get("_client_request_id")
            if idempotency_key:
                existing = session.execute(select(jobs).where(
                    jobs.c.owner_id == uuid.UUID(job.owner_id),
                    jobs.c.video_id == uuid.UUID(job.video_id),
                    jobs.c.config["_client_request_id"].as_string() == idempotency_key,
                ).limit(1)).mappings().first()
                if existing:
                    return self._load(existing)
            active_states = ("pending", "processing")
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
                runpod_attempt_id=(
                    uuid.UUID(job.runpod_attempt_id) if job.runpod_attempt_id else None
                ),
                runpod_request_id=job.runpod_request_id,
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

    def prepare_runpod_attempt(self, job_id, attempt_id):
        """Persist a fresh attempt before any external dispatch occurs."""
        job_uuid = uuid.UUID(job_id)
        attempt_uuid = uuid.UUID(attempt_id)
        now = datetime.now(timezone.utc)
        with self.database.get_session() as session:
            row = session.execute(select(jobs).where(
                jobs.c.id == job_uuid
            ).with_for_update()).mappings().first()
            if (
                row is None
                or row["state"] != JobStatus.PENDING.value
                or row.get("runpod_attempt_id") is not None
            ):
                return False
            session.execute(update(jobs).where(jobs.c.id == job_uuid).values(
                runpod_attempt_id=attempt_uuid,
                runpod_request_id=None,
                updated_at=now,
            ))
            return True

    def record_runpod_request(self, job_id, attempt_id, request_id):
        """Bind the provider id to the attempt that produced it."""
        job_uuid = uuid.UUID(job_id)
        attempt_uuid = uuid.UUID(attempt_id)
        now = datetime.now(timezone.utc)
        with self.database.get_session() as session:
            row = session.execute(select(jobs).where(
                jobs.c.id == job_uuid
            ).with_for_update()).mappings().first()
            if row is None or row.get("runpod_attempt_id") != attempt_uuid:
                return False
            session.execute(update(jobs).where(jobs.c.id == job_uuid).values(
                runpod_request_id=str(request_id), updated_at=now,
            ))
            return True

    def update_bridge_progress(
        self, job_id, attempt_id, *, percent, stage, frame_current,
        frame_total, message,
    ):
        """Persist progress only for the current live RunPod attempt."""
        job_uuid = uuid.UUID(job_id)
        attempt_uuid = uuid.UUID(attempt_id)
        now = datetime.now(timezone.utc)
        with self.database.get_session() as session:
            row = session.execute(select(jobs).where(
                jobs.c.id == job_uuid
            ).with_for_update()).mappings().first()
            if row is None:
                return None
            if row.get("runpod_attempt_id") != attempt_uuid:
                return "stale_attempt"
            if row["state"] != JobStatus.PROCESSING.value:
                return row["state"]
            current = int(row.get("progress_percent") or 0)
            if int(percent) < current:
                return "progress_regression"
            session.execute(update(jobs).where(jobs.c.id == job_uuid).values(
                progress_percent=int(percent),
                stage=str(stage),
                processed_frames=int(frame_current),
                total_frames=int(frame_total),
                message=str(message),
                updated_at=now,
            ))
            return "updated"

    def claim_bridge_job(
        self, job_id, worker_class, *, attempt_id, lease_expires_at=None,
    ):
        """Return (job, won_claim); only PENDING may acquire the bridge lease."""
        job_uuid = uuid.UUID(job_id)
        now = datetime.now(timezone.utc)
        with self.database.get_session() as session:
            row = session.execute(select(jobs).where(
                jobs.c.id == job_uuid
            ).with_for_update()).mappings().first()
            if row is None:
                return None, False
            won_claim = (
                row["state"] == JobStatus.PENDING.value
                and row.get("runpod_attempt_id") == uuid.UUID(attempt_id)
            )
            if won_claim:
                row = session.execute(update(jobs).where(jobs.c.id == job_uuid).values(
                    state=JobStatus.PROCESSING.value, worker_id="gpu-primary",
                    claimed_worker_class=worker_class,
                    lease_expires_at=lease_expires_at or now + timedelta(hours=4),
                    started_at=func.coalesce(jobs.c.started_at, now), updated_at=now,
                ).returning(jobs)).mappings().one()
            return self._load(row), won_claim

    def finalize_bridge_job(
        self, job_id, status, *, attempt_id, payload=None, error=None, publish=None,
    ):
        """Commit one bridge outcome; duplicate/late callbacks are read-only.

        Uploaded bytes must already be staged. ``publish`` runs only for the
        winning completion under the row lock and performs local atomic renames,
        returning artifact records to persist in this same transaction.
        """
        status = JobStatus(status)
        if status not in {JobStatus.COMPLETED, JobStatus.BLOCKED, JobStatus.FAILED}:
            raise ValueError("invalid_bridge_outcome")
        job_uuid = uuid.UUID(job_id)
        with self.database.get_session() as session:
            row = session.execute(select(jobs).where(
                jobs.c.id == job_uuid
            ).with_for_update()).mappings().first()
            if row is None:
                return None
            if row.get("runpod_attempt_id") != uuid.UUID(attempt_id):
                return "stale_attempt"
            if row["state"] != JobStatus.PROCESSING.value:
                return row["state"]
            now = datetime.now(timezone.utc)
            records = publish(self._load(row)) if publish is not None else ()
            for artifact in records:
                session.execute(self._artifact_upsert(self._artifact_values(job_id, artifact, now)))
            if payload is not None:
                result = dict(payload)
                result.setdefault("schema_version", 1)
                session.execute(pg_insert(job_results).values(
                    job_id=job_uuid, payload=result, artifact_state="available",
                    created_at=now, expires_at=now + self.retention,
                ).on_conflict_do_update(
                    index_elements=[job_results.c.job_id],
                    set_={"payload": result, "artifact_state": "available", "expires_at": now + self.retention},
                ))
            session.execute(update(jobs).where(jobs.c.id == job_uuid).values(
                state=status.value, error_summary=error, completed_at=now,
                lease_expires_at=None, worker_id=None, updated_at=now,
                progress_percent=100 if status == JobStatus.COMPLETED else row["progress_percent"],
            ))
            session.execute(insert(job_events).values(
                job_id=job_uuid, event_type=status.value,
                payload={"schema_version": 1, "source": "runpod_bridge"}, created_at=now,
            ))
            return status.value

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
                values.update(worker_id="gpu-primary", lease_expires_at=now + timedelta(minutes=5))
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
                jobs.c.state.in_((JobStatus.PENDING.value, JobStatus.PROCESSING.value))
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

    def claim_next(
        self, worker_id: str, lease_seconds: int,
        allowed_modules=None, worker_class=None,
    ):
        if not worker_id.strip() or lease_seconds <= 0:
            raise ValueError("worker_id and a positive lease_seconds are required")
        now = datetime.now(timezone.utc)
        with self.database.get_session() as session:
            query = claim_candidate_query(allowed_modules)
            skipped = []
            ready = None
            while True:
                candidate = session.execute(
                    query.where(jobs.c.id.not_in(skipped)) if skipped else query
                ).mappings().first()
                if candidate is None:
                    return None
                config = candidate["config"] or {}
                required = set()
                if candidate["module_id"] in {"hide_video_2", "hide_video_7"}:
                    required.update(required_processor_capabilities(config))
                    required.update(config.get("_required_model_capabilities", ()))
                if not required:
                    break
                if ready is None:
                    # The same transaction checks this worker, not an arbitrary
                    # worker that happened to qualify at submission time.
                    statement = select(worker_model_inventory.c.model_key).join(
                        model_releases, worker_model_inventory.c.release_id == model_releases.c.id,
                    ).where(
                        model_releases.c.active.is_(True),
                        worker_model_inventory.c.worker_id == worker_id,
                        worker_model_inventory.c.worker_class == "cpu-video",
                        worker_model_inventory.c.state == "ready",
                        worker_model_inventory.c.last_heartbeat > now - timedelta(
                            seconds=CAPABILITY_HEARTBEAT_MAX_AGE_SECONDS),
                        worker_model_inventory.c.model_key.in_(tuple(CAPABILITIES)),
                    )
                    ready = set(session.execute(statement).scalars()) if worker_class == "cpu-video" else set()
                if required.issubset(ready):
                    break
                # Do not claim/fail incompatible jobs or starve eligible base
                # jobs behind them. Locks are released when this short claim
                # transaction finishes; priority/FIFO and SKIP LOCKED remain.
                skipped.append(candidate["id"])
            row = session.execute(
                update(jobs).where(
                    jobs.c.id == candidate["id"], jobs.c.state == "pending"
                ).values(
                    state="processing", worker_id=worker_id,
                    claimed_worker_class=worker_class,
                    lease_expires_at=now + timedelta(seconds=lease_seconds),
                    started_at=func.coalesce(jobs.c.started_at, now), updated_at=now,
                ).returning(jobs)
            ).mappings().one()
            record = dict(row)
            record["result_payload"] = None
            return self._load(record)

    def claim_job(
        self, job_id: str, worker_id: str, lease_seconds: int,
        allowed_modules=None, worker_class=None,
    ):
        """Atomically claim one specific pending job for a worker invocation."""
        if not worker_id.strip() or lease_seconds <= 0:
            raise ValueError("worker_id and a positive lease_seconds are required")
        try:
            job_uuid = uuid.UUID(str(job_id))
        except (TypeError, ValueError):
            return None
        now = datetime.now(timezone.utc)
        with self.database.get_session() as session:
            query = select(jobs).where(
                jobs.c.id == job_uuid,
                jobs.c.state == "pending",
                jobs.c.attempt_count < jobs.c.max_attempts,
            )
            if allowed_modules is not None:
                allowed = tuple(dict.fromkeys(str(module) for module in allowed_modules))
                query = query.where(jobs.c.module_id.in_(allowed) if allowed else False)
            candidate = session.execute(
                query.with_for_update(skip_locked=True)
            ).mappings().first()
            if candidate is None:
                return None
            row = session.execute(
                update(jobs).where(
                    jobs.c.id == job_uuid,
                    jobs.c.state == "pending",
                ).values(
                    state="processing", worker_id=worker_id,
                    claimed_worker_class=worker_class,
                    lease_expires_at=now + timedelta(seconds=lease_seconds),
                    started_at=func.coalesce(jobs.c.started_at, now), updated_at=now,
                ).returning(jobs)
            ).mappings().one()
            record = dict(row)
            record["result_payload"] = None
            return self._load(record)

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
        byte_size=None, checksum=None, payload=None, artifacts=None,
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
            for artifact in artifacts or []:
                values = self._artifact_values(job_id, artifact, now)
                session.execute(self._artifact_upsert(values))
            return True

    def fail_owned(self, job_id: str, worker_id: str, reason_code: str) -> bool:
        """Fail unavailable model work only while this worker still owns its lease."""
        if reason_code != "model_capability_unavailable":
            raise ValueError("Unsupported failure reason")
        now = datetime.now(timezone.utc)
        job_uuid = uuid.UUID(job_id)
        with self.database.get_session() as session:
            result = session.execute(update(jobs).where(
                jobs.c.id == job_uuid,
                jobs.c.state == JobStatus.PROCESSING.value,
                jobs.c.worker_id == worker_id,
                jobs.c.lease_expires_at > now,
            ).values(
                state=JobStatus.FAILED.value,
                error_summary=reason_code,
                message="A proteção selecionada ainda não está disponível neste ambiente.",
                completed_at=now, lease_expires_at=None, worker_id=None, updated_at=now,
            ))
            if result.rowcount != 1:
                return False
            session.execute(insert(job_events).values(
                job_id=job_uuid, event_type=JobStatus.FAILED.value,
                payload={"schema_version": 1, "reason": reason_code}, created_at=now,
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
            session.execute(update(job_artifacts).where(
                job_artifacts.c.job_id == uuid.UUID(job_id)
            ).values(state="expired"))
            return result.rowcount == 1
