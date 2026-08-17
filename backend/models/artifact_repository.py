"""Persistence helpers for immutable model releases and worker readiness."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from backend.persistence.models import (
    model_releases,
    model_update_events,
    worker_model_inventory,
)

WORKER_STATES = frozenset({"starting", "syncing", "verifying", "warming", "ready", "degraded", "blocked"})


def validate_worker_state(state: str) -> str:
    if state not in WORKER_STATES:
        raise ValueError("invalid_worker_state")
    return state


def bounded_worker_message(message: str) -> str:
    return str(message or "")[:500]


class PostgresModelRepository:
    def __init__(self, database):
        self.database = database

    def active_release(self) -> dict[str, Any] | None:
        with self.database.get_session() as session:
            row = session.execute(select(model_releases).where(model_releases.c.active.is_(True))).mappings().first()
            return dict(row) if row else None

    def list_releases(self) -> list[dict[str, Any]]:
        with self.database.get_session() as session:
            rows = session.execute(select(model_releases).order_by(model_releases.c.created_at.desc())).mappings()
            return [dict(row) for row in rows]

    def worker_inventory(self) -> list[dict[str, Any]]:
        with self.database.get_session() as session:
            rows = session.execute(
                select(worker_model_inventory).order_by(
                    worker_model_inventory.c.worker_id,
                    worker_model_inventory.c.model_key,
                )
            ).mappings()
            return [dict(row) for row in rows]

    def events(self, limit: int = 100) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 250))
        with self.database.get_session() as session:
            rows = session.execute(
                select(model_update_events)
                .order_by(model_update_events.c.created_at.desc())
                .limit(safe_limit)
            ).mappings()
            return [dict(row) for row in rows]

    def record_worker_state(
        self,
        *,
        worker_id: str,
        release_id: UUID,
        model_key: str,
        version: str,
        state: str,
        observed_sha256: str | None = None,
        message: str = "",
        verified_at: datetime | None = None,
    ) -> None:
        values = {
            "id": uuid4(),
            "worker_id": worker_id[:128],
            "release_id": release_id,
            "model_key": model_key[:96],
            "version": version[:64],
            "observed_sha256": observed_sha256,
            "state": validate_worker_state(state),
            "message": bounded_worker_message(message),
            "verified_at": verified_at,
            "last_heartbeat": datetime.now(timezone.utc),
        }
        statement = pg_insert(worker_model_inventory).values(**values)
        statement = statement.on_conflict_do_update(
            constraint="uq_worker_model_inventory",
            set_={key: value for key, value in values.items() if key != "id"},
        )
        with self.database.get_session() as session:
            session.execute(statement)

    def promote_release(self, release_id: UUID, actor_user_id: UUID | None = None) -> None:
        now = datetime.now(timezone.utc)
        with self.database.get_session() as session:
            session.execute(select(model_releases.c.id).where(model_releases.c.id == release_id).with_for_update()).scalar_one()
            session.execute(
                update(model_releases)
                .where(model_releases.c.active.is_(True), model_releases.c.id != release_id)
                .values(active=False, status="retired", updated_at=now)
            )
            session.execute(
                update(model_releases)
                .where(model_releases.c.id == release_id)
                .values(active=True, status="approved", promoted_at=now, updated_at=now)
            )
            session.execute(model_update_events.insert().values(
                release_id=release_id,
                event_type="release_promoted",
                actor_user_id=actor_user_id,
                payload={},
            ))

    def rollback_release(self, release_id: UUID, actor_user_id: UUID | None = None) -> None:
        self.promote_release(release_id, actor_user_id)
        with self.database.get_session() as session:
            session.execute(model_update_events.insert().values(
                release_id=release_id,
                event_type="release_rollback",
                actor_user_id=actor_user_id,
                payload={},
            ))
