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
EXPECTED_SCHEMA_REVISION = "0012"


@dataclass(frozen=True)
class DatabaseReadiness:
    ready: bool
    reason: str
    revision: Optional[str] = None


class Database:
    def __init__(
        self,
        settings: DatabaseSettings,
        *,
        engine: Optional[Engine] = None,
        expected_revision: str = EXPECTED_SCHEMA_REVISION,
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

        if revision != self.expected_revision:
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
