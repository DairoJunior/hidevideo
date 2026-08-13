"""Durable brute-force protection shared by all web processes."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from backend.persistence.database import Database
from backend.persistence.models import login_attempts


class PostgresLoginAttemptRepository:
    def __init__(self, database: Database, max_failures=5, window_seconds=300, lockout_seconds=900):
        self._database = database
        self.max_failures = max_failures
        self.window = timedelta(seconds=window_seconds)
        self.lockout = timedelta(seconds=lockout_seconds)

    @staticmethod
    def _identity(username: str, ip: str):
        return (username or "").strip().lower(), (ip or "")[:128]

    def is_locked(self, username: str, ip: str) -> float:
        name, client = self._identity(username, ip)
        now = datetime.now(timezone.utc)
        with self._database.get_session() as session:
            locked_until = session.execute(select(login_attempts.c.locked_until).where(
                login_attempts.c.normalized_username == name,
                login_attempts.c.client_key == client,
            )).scalar_one_or_none()
        return max(0.0, (locked_until - now).total_seconds()) if locked_until else 0.0

    def record_failure(self, username: str, ip: str) -> None:
        name, client = self._identity(username, ip)
        now = datetime.now(timezone.utc)
        with self._database.get_session() as session:
            row = session.execute(select(login_attempts).where(
                login_attempts.c.normalized_username == name,
                login_attempts.c.client_key == client,
            ).with_for_update()).mappings().first()
            if not row or now - row["window_started_at"] >= self.window:
                failures, window_started = 1, now
            else:
                failures, window_started = row["failure_count"] + 1, row["window_started_at"]
            locked_until = now + self.lockout if failures >= self.max_failures else None
            if locked_until:
                failures, window_started = 0, now
            statement = pg_insert(login_attempts).values(
                normalized_username=name, client_key=client, failure_count=failures,
                window_started_at=window_started, locked_until=locked_until, updated_at=now,
            ).on_conflict_do_update(
                constraint="uq_login_attempts_identity",
                set_={"failure_count": failures, "window_started_at": window_started,
                      "locked_until": locked_until, "updated_at": now},
            )
            session.execute(statement)

    def record_success(self, username: str, ip: str) -> None:
        name, client = self._identity(username, ip)
        with self._database.get_session() as session:
            session.execute(delete(login_attempts).where(
                login_attempts.c.normalized_username == name,
                login_attempts.c.client_key == client,
            ))
