"""SQL statements implementing exclusive, expiring GPU worker leases."""

import uuid
from datetime import timedelta

from sqlalchemy import case, select, update

from backend.persistence.models import jobs


def claim_candidate_query(allowed_modules=None):
    query = (
        select(jobs)
        .where(jobs.c.state == "pending", jobs.c.attempt_count < jobs.c.max_attempts)
    )
    if allowed_modules is not None:
        allowed = tuple(dict.fromkeys(str(module) for module in allowed_modules))
        if not allowed:
            query = query.where(False)
        else:
            query = query.where(jobs.c.module_id.in_(allowed))
    return (
        query.order_by(jobs.c.priority.desc(), jobs.c.queue_sequence)
        .limit(1)
        .with_for_update(skip_locked=True)
    )


def renew_lease_statement(job_id, worker_id, now, lease_seconds):
    return (
        update(jobs)
        .where(
            jobs.c.id == uuid.UUID(str(job_id)),
            jobs.c.worker_id == worker_id,
            jobs.c.state == "processing",
            jobs.c.lease_expires_at > now,
        )
        .values(lease_expires_at=now + timedelta(seconds=lease_seconds), updated_at=now)
    )


def complete_owned_statement(job_id, worker_id, now):
    return (
        update(jobs)
        .where(
            jobs.c.id == uuid.UUID(str(job_id)),
            jobs.c.worker_id == worker_id,
            jobs.c.state == "processing",
            jobs.c.lease_expires_at > now,
        )
        .values(
            state="completed", progress_percent=100, completed_at=now,
            lease_expires_at=None, updated_at=now,
        )
    )


def requeue_expired_statement(now):
    next_attempt = jobs.c.attempt_count + 1
    next_state = case(
        (next_attempt >= jobs.c.max_attempts, "failed"),
        else_="pending",
    )
    return (
        update(jobs)
        .where(
            jobs.c.state == "processing",
            jobs.c.lease_expires_at.is_not(None),
            jobs.c.lease_expires_at <= now,
        )
        .values(
            state=next_state,
            attempt_count=next_attempt,
            worker_id=None,
            lease_expires_at=None,
            updated_at=now,
            message="Worker lease expired; job safely requeued.",
        )
    )
