"""Thin adapter for durable PostgreSQL session revocation."""

from datetime import datetime, timezone

from backend.auth.postgres_session_repository import PostgresSessionRepository
from backend.persistence.database import get_database


def _repository() -> PostgresSessionRepository:
    return PostgresSessionRepository(get_database())


def revoke(jti: str, exp: int, user_id: str) -> None:
    if jti and user_id:
        _repository().revoke(jti, user_id, datetime.fromtimestamp(exp, tz=timezone.utc))


def is_revoked(jti: str) -> bool:
    return _repository().is_revoked(jti) if jti else False
