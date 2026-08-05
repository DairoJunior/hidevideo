"""PostgreSQL user repository (stub, ready to implement).

This is intentionally not wired in yet. It documents the exact interface a
Postgres-backed store must satisfy so the app can switch from the local JSON
file to Postgres by changing only ``get_user_repository()`` in
``dependencies.py`` and setting ``AUTH_DB_URL``.

Suggested schema:

    CREATE TABLE users (
        id           TEXT PRIMARY KEY,
        username     TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        role         TEXT NOT NULL DEFAULT 'user',
        created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
        active       BOOLEAN NOT NULL DEFAULT TRUE
    );

To implement: add a driver (e.g. ``psycopg[binary]``) to requirements and fill
in each method. Keep the return types identical to ``FileUserRepository``.
"""

from typing import List, Optional

from backend.auth.models import User
from backend.auth.user_repository import UserRepository


class PostgresUserRepository(UserRepository):
    def __init__(self, dsn: str):
        # Example: self._pool = psycopg_pool.ConnectionPool(dsn)
        self._dsn = dsn
        raise NotImplementedError(
            "PostgresUserRepository is a stub. Install a Postgres driver and "
            "implement the methods, then point get_user_repository() at it."
        )

    def get_by_username(self, username: str) -> Optional[User]:  # pragma: no cover
        raise NotImplementedError

    def get_by_id(self, user_id: str) -> Optional[User]:  # pragma: no cover
        raise NotImplementedError

    def list_users(self) -> List[User]:  # pragma: no cover
        raise NotImplementedError

    def create(self, user: User) -> User:  # pragma: no cover
        raise NotImplementedError

    def update(self, user: User) -> User:  # pragma: no cover
        raise NotImplementedError

    def delete(self, user_id: str) -> bool:  # pragma: no cover
        raise NotImplementedError

    def count(self) -> int:  # pragma: no cover
        raise NotImplementedError
