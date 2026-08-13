"""Thin adapter for PostgreSQL-backed login rate limiting."""

from backend.auth.postgres_login_attempt_repository import PostgresLoginAttemptRepository
from backend.persistence.database import get_database


class LoginRateLimiter:
    def _repository(self) -> PostgresLoginAttemptRepository:
        return PostgresLoginAttemptRepository(get_database())

    def is_locked(self, username: str, ip: str) -> float:
        return self._repository().is_locked(username, ip)

    def record_failure(self, username: str, ip: str) -> None:
        self._repository().record_failure(username, ip)

    def record_success(self, username: str, ip: str) -> None:
        self._repository().record_success(username, ip)


rate_limiter = LoginRateLimiter()
