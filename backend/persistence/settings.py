"""Environment-backed database configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit


def _positive_int(name: str, default: int) -> int:
    raw = os.environ.get(name, str(default)).strip()
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer") from exc
    if value < 0:
        raise RuntimeError(f"{name} must not be negative")
    return value


def _require_verified_tls(database_url: str) -> None:
    parsed = urlsplit(database_url)
    host = (parsed.hostname or "").lower()
    local_environment = os.environ.get("HIDEVIDEO_ENVIRONMENT", "").strip().lower() == "local"
    trusted_local_hosts = {"", "localhost", "127.0.0.1", "::1", "db"}
    if host in trusted_local_hosts or (local_environment and host == "local-db"):
        return
    sslmode = parse_qs(parsed.query).get("sslmode", [os.environ.get("PGSSLMODE", "")])[-1]
    if sslmode != "verify-full":
        raise RuntimeError("Remote DATABASE_URL requires sslmode=verify-full")
    if not (os.environ.get("PGSSLROOTCERT", "").strip()):
        raise RuntimeError("Remote DATABASE_URL requires PGSSLROOTCERT")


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
        _require_verified_tls(database_url)

        migration_url = os.environ.get("MIGRATION_DATABASE_URL", "").strip()
        return cls(
            database_url=database_url,
            migration_database_url=migration_url or database_url,
            pool_size=_positive_int("DATABASE_POOL_SIZE", 5),
            max_overflow=_positive_int("DATABASE_MAX_OVERFLOW", 2),
            pool_timeout=_positive_int("DATABASE_POOL_TIMEOUT", 10),
        )
