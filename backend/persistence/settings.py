"""Environment-backed database configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _positive_int(name: str, default: int) -> int:
    raw = os.environ.get(name, str(default)).strip()
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer") from exc
    if value < 0:
        raise RuntimeError(f"{name} must not be negative")
    return value


@dataclass(frozen=True)
class DatabaseSettings:
    database_url: str
    migration_database_url: str
    pool_size: int = 5
    max_overflow: int = 2
    pool_timeout: int = 10
    schema: str = "hidevideo"

    @classmethod
    def from_env(cls) -> "DatabaseSettings":
        database_url = os.environ.get("DATABASE_URL", "").strip()
        if not database_url:
            raise RuntimeError("DATABASE_URL is required")

        migration_url = os.environ.get("MIGRATION_DATABASE_URL", "").strip()
        return cls(
            database_url=database_url,
            migration_database_url=migration_url or database_url,
            pool_size=_positive_int("DATABASE_POOL_SIZE", 5),
            max_overflow=_positive_int("DATABASE_MAX_OVERFLOW", 2),
            pool_timeout=_positive_int("DATABASE_POOL_TIMEOUT", 10),
        )
