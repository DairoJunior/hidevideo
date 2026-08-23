"""PostgreSQL statements for serialized, idempotent quota accounting."""

from __future__ import annotations

import uuid

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from backend.persistence.models import usage_ledger, usage_periods


def increment_period_statement(period_id: str, media_kind: str, limit: int | None):
    if media_kind not in {"video", "image"}:
        raise ValueError("Unsupported billable media kind")
    if limit is not None and limit < 0:
        raise ValueError("Quota limit cannot be negative")
    counter = usage_periods.c.video_used if media_kind == "video" else usage_periods.c.image_used
    statement = update(usage_periods).where(usage_periods.c.id == uuid.UUID(period_id))
    if limit is not None:
        statement = statement.where(counter < limit)
    return statement.values({counter.key: counter + 1}).returning(counter)


def ledger_insert_statement(
    *, user_id: str, period_id: str, media_kind: str, idempotency_key: str
):
    if media_kind not in {"video", "image"}:
        raise ValueError("Unsupported billable media kind")
    if not idempotency_key or len(idempotency_key) > 128:
        raise ValueError("A bounded idempotency key is required")
    return (
        pg_insert(usage_ledger)
        .values(
            user_id=uuid.UUID(user_id),
            period_id=uuid.UUID(period_id),
            media_kind=media_kind,
            idempotency_key=idempotency_key,
            delta=1,
        )
        .on_conflict_do_nothing(index_elements=[usage_ledger.c.user_id, usage_ledger.c.idempotency_key])
        .returning(usage_ledger.c.id)
    )
