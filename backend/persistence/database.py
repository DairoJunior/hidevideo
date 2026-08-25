"""SQLAlchemy engine, sessions, and fail-closed readiness checks."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Lock
from typing import Iterator, Optional

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from backend.persistence.settings import DatabaseSettings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DatabaseReadiness:
    ready: bool
    reason: str
    revision: Optional[str] = None


def _revision_at_least(current: Optional[str], expected: str) -> bool:
    """Whether the schema at ``current`` is one this build can serve: the
    revision it was written against, or a later one.

    Exact equality was the earlier rule, and it made every schema move an outage
    in both directions. Migrating to 0012 took every running 0011 process out of
    service; deploying an 0012 build before the migration did the same in
    reverse. There was no ordering without a window, and no rollback across a
    migration at all.

    What the looser rule gives up is the guarantee that a build never meets a
    schema it does not know, so it holds only while migrations are additive:
    expand/contract, where a column or table is added in one release and removed
    only once no build that reads it is still running. A migration that drops or
    renames something a live revision uses will now pass this gate. That
    discipline is the price of the rule, and it is written down in
    deploy/fly/README.md rather than only here.

    Anything that is not a plain revision number on both sides falls back to
    exact equality. Alembic revisions here are zero-padded integers, but nothing
    enforces that, and a pair this cannot order is a pair it must not guess
    about — which also keeps a missing ``alembic_version`` row (``None``) out of
    service rather than reading it as revision zero.

    Kept in lockstep with go/internal/db/db.go's revisionAtLeast.
    """
    try:
        return int(current) >= int(expected)
    except (TypeError, ValueError):
        return current == expected


class Database:
    def __init__(
        self,
        settings: DatabaseSettings,
        *,
        engine: Optional[Engine] = None,
        expected_revision: str = "0011",
    ):
        self.settings = settings
        self.expected_revision = expected_revision
        self.engine = engine or create_engine(
            settings.database_url,
            pool_pre_ping=True,
            pool_size=settings.pool_size,
            max_overflow=settings.max_overflow,
            pool_timeout=settings.pool_timeout,
        )
        self._session_factory = sessionmaker(
            bind=self.engine,
            expire_on_commit=False,
            class_=Session,
        )

    @contextmanager
    def get_session(self) -> Iterator[Session]:
        session = self._session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def check_ready(self) -> DatabaseReadiness:
        try:
            with self.engine.connect() as connection:
                connection.execute(text("select 1")).scalar_one()
                revision = connection.execute(
                    text("select version_num from alembic_version")
                ).scalar_one_or_none()
        except Exception as exc:
            logger.warning("Database readiness check failed: %s", exc)
            return DatabaseReadiness(False, "database_unreachable")

        if not _revision_at_least(revision, self.expected_revision):
            return DatabaseReadiness(False, "migration_required", revision)
        return DatabaseReadiness(True, "ready", revision)


_database: Optional[Database] = None
_database_lock = Lock()


def get_database() -> Database:
    global _database
    if _database is None:
        with _database_lock:
            if _database is None:
                _database = Database(DatabaseSettings.from_env())
    return _database
