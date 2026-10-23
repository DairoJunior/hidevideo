"""Persistence helpers for immutable model releases and worker readiness."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from backend.models.capability_catalog import CAPABILITIES

from backend.persistence.models import (
    model_artifacts,
    model_releases,
    model_update_events,
    worker_model_inventory,
)

WORKER_STATES = frozenset({
    "starting", "syncing", "verifying", "warming", "ready", "degraded", "blocked",
    "missing", "incompatible", "disabled", "optional",
})
CAPABILITY_HEARTBEAT_MAX_AGE_SECONDS = 300
MODEL_CAPABLE_WORKER_CLASSES = frozenset({"cpu-video", "gpu-video", "model-lab"})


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

    def ready_worker_for_capabilities(
        self, model_keys, *, worker_classes=("cpu-video", "gpu-video"),
    ) -> bool:
        required = frozenset(model_keys)
        eligible_worker_classes = frozenset(worker_classes)
        if (
            not required
            or not required.issubset(CAPABILITIES)
            or not eligible_worker_classes
            or not eligible_worker_classes.issubset(MODEL_CAPABLE_WORKER_CLASSES)
        ):
            return False
        statement = select(
            worker_model_inventory.c.worker_id, worker_model_inventory.c.model_key,
        ).join(
            model_releases, worker_model_inventory.c.release_id == model_releases.c.id,
        ).where(
            model_releases.c.active.is_(True),
            worker_model_inventory.c.state == "ready",
            worker_model_inventory.c.worker_class.in_(sorted(eligible_worker_classes)),
            worker_model_inventory.c.last_heartbeat > (
                datetime.now(timezone.utc) - timedelta(seconds=CAPABILITY_HEARTBEAT_MAX_AGE_SECONDS)
            ),
            worker_model_inventory.c.model_key.in_(sorted(required)),
        )
        with self.database.get_session() as session:
            workers = {}
            for row in session.execute(statement).mappings():
                workers.setdefault(row["worker_id"], set()).add(row["model_key"])
            return any(required.issubset(keys) for keys in workers.values())

    def seed_manifest(self, manifest, manifest_sha256: str, *, activate: bool = False) -> UUID:
        release_id = uuid4()
        total = sum(item.size_bytes for item in manifest.artifacts)
        with self.database.get_session() as session:
            statement = pg_insert(model_releases).values(
                id=release_id,
                release=manifest.release,
                # A candidate must be inserted inactive.  PostgreSQL enforces a
                # single active release, so inserting it active before retiring
                # the current release violates uq_model_releases_one_active.
                # Promotion below performs the ordered, locked transition.
                status="candidate",
                active=False,
                manifest_sha256=manifest_sha256,
                artifact_count=len(manifest.artifacts),
                total_size_bytes=total,
                promoted_at=None,
            ).on_conflict_do_nothing(index_elements=[model_releases.c.release])
            session.execute(statement)
            release_id = session.execute(
                select(model_releases.c.id).where(model_releases.c.release == manifest.release)
            ).scalar_one()
            for artifact in manifest.artifacts:
                session.execute(pg_insert(model_artifacts).values(
                    id=uuid4(), release_id=release_id, model_key=artifact.id,
                    version=artifact.version, r2_key=artifact.r2_key,
                    sha256=artifact.sha256, size_bytes=artifact.size_bytes,
                    destination=artifact.destination, required=artifact.required,
                    modules=list(artifact.modules), runtime_constraint=artifact.runtime_constraint or None,
                ).on_conflict_do_nothing(constraint="uq_model_artifact_key_version"))
            session.execute(model_update_events.insert().values(
                release_id=release_id,
                event_type="release_seeded",
                payload={"active": activate, "artifact_count": len(manifest.artifacts)},
            ))
        if activate:
            self.promote_release(release_id)
        return release_id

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
        worker_class: str | None = None,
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
            "worker_class": worker_class,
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
