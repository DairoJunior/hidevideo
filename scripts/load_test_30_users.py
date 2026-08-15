#!/usr/bin/env python3
"""Local-only authenticated load smoke for thirty synthetic users."""

from __future__ import annotations

import argparse
import math
import os
import secrets
import statistics
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from urllib.parse import urlsplit
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def require_loopback_database(database_url: str) -> None:
    host = (urlsplit(database_url).hostname or "").lower()
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise RuntimeError("load test requires local PostgreSQL")


def summarize(results):
    durations = sorted(float(result["seconds"]) for result in results)
    successes = sum(bool(result["ok"]) for result in results)
    rank = max(0, math.ceil(0.95 * len(durations)) - 1)
    return {
        "requests": len(results),
        "successes": successes,
        "errors": len(results) - successes,
        "mean_ms": round(statistics.fmean(durations) * 1000, 1),
        "p95_ms": round(durations[rank] * 1000, 1),
        "max_ms": round(durations[-1] * 1000, 1),
    }


def _request(session, method, url, **kwargs):
    started = time.perf_counter()
    try:
        response = session.request(method, url, timeout=20, **kwargs)
        return {
            "ok": 200 <= response.status_code < 300,
            "seconds": time.perf_counter() - started,
            "status": response.status_code,
        }
    except Exception as exc:
        return {
            "ok": False,
            "seconds": time.perf_counter() - started,
            "status": type(exc).__name__,
        }


def run(base_url: str, users_count: int = 30, rounds: int = 5):
    import requests
    from sqlalchemy import delete

    from backend.auth.models import ALL_MODULES, User
    from backend.auth.postgres_user_repository import PostgresUserRepository
    from backend.auth.security import hash_password
    from backend.persistence.database import get_database
    from backend.persistence.models import users

    parsed_base = urlsplit(base_url)
    if parsed_base.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise RuntimeError("load target must be a local HideVideo server")
    database = get_database()
    require_loopback_database(database.settings.database_url)

    password = secrets.token_urlsafe(24)
    prefix = f"load-{uuid.uuid4().hex[:10]}"
    identities = []
    repository = PostgresUserRepository(database)
    try:
        for index in range(users_count):
            user = User(
                id=str(uuid.uuid4()),
                username=f"{prefix}-{index:02d}",
                password_hash=hash_password(password),
                created_at=datetime.now(timezone.utc).isoformat(),
                allowed_modules=list(ALL_MODULES),
            )
            repository.create(user)
            identities.append(user)

        def virtual_user(user):
            session = requests.Session()
            results = [_request(
                session,
                "POST",
                f"{base_url}/api/auth/login",
                json={"username": user.username, "password": password},
            )]
            if not results[0]["ok"]:
                return results
            for _ in range(rounds):
                results.extend((
                    _request(session, "GET", f"{base_url}/api/auth/me"),
                    _request(session, "GET", f"{base_url}/api/runtime/capabilities"),
                    _request(
                        session,
                        "POST",
                        f"{base_url}/api/runtime/recommend",
                        json={"module_id": "hide_video_2", "requested_route": "auto"},
                    ),
                ))
            return results

        all_results = []
        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=users_count) as executor:
            futures = [executor.submit(virtual_user, user) for user in identities]
            for future in as_completed(futures):
                all_results.extend(future.result())
        summary = summarize(all_results)
        summary["users"] = users_count
        summary["wall_seconds"] = round(time.perf_counter() - started, 2)
        return summary
    finally:
        if identities:
            ids = [uuid.UUID(user.id) for user in identities]
            with database.get_session() as session:
                session.execute(delete(users).where(users.c.id.in_(ids)))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--users", type=int, default=30)
    parser.add_argument("--rounds", type=int, default=5)
    args = parser.parse_args()
    if args.users != 30:
        raise SystemExit("acceptance run requires exactly 30 users")
    if args.rounds < 1:
        raise SystemExit("rounds must be positive")
    print(run(args.base_url.rstrip("/"), args.users, args.rounds))


if __name__ == "__main__":
    main()
