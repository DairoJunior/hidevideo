"""Durable session revocation storage."""

import hashlib
import uuid
from datetime import datetime, timezone

from sqlalchemy import insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from backend.persistence.database import Database
from backend.persistence.models import sessions


def _token_hash(jti: str) -> str:
    return hashlib.sha256(jti.encode("utf-8")).hexdigest()


class PostgresSessionRepository:
    def __init__(self, database: Database):
        self._database = database

    def revoke(self, jti: str, user_id: str, expires_at: datetime) -> None:
        if not jti:
            return
        now = datetime.now(timezone.utc)
        statement = pg_insert(sessions).values(
            id=uuid.uuid4(), user_id=uuid.UUID(user_id), token_hash=_token_hash(jti),
            created_at=now, expires_at=expires_at, revoked_at=now, revoked_reason="logout",
        ).on_conflict_do_update(
            index_elements=[sessions.c.token_hash],
            set_={"revoked_at": now, "revoked_reason": "logout"},
        )
        with self._database.get_session() as session:
            session.execute(statement)

    def is_revoked(self, jti: str) -> bool:
        if not jti:
            return False
        with self._database.get_session() as session:
            value = session.execute(select(sessions.c.revoked_at).where(
                sessions.c.token_hash == _token_hash(jti),
                sessions.c.expires_at > datetime.now(timezone.utc),
            )).scalar_one_or_none()
            return value is not None
