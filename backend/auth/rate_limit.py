"""In-memory login rate limiter (brute-force protection).

Tracks failed attempts per key (username + client IP). After too many failures
within a window, further attempts are rejected until a cooldown elapses. This
is per-process; for multi-process deployments move this to Redis/DB.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

MAX_FAILURES = 5          # failures allowed within the window
WINDOW_SECONDS = 300      # rolling window (5 min)
LOCKOUT_SECONDS = 900     # lockout duration after exceeding failures (15 min)


@dataclass
class _Entry:
    failures: list[float] = field(default_factory=list)
    locked_until: float = 0.0


class LoginRateLimiter:
    def __init__(self):
        self._data: dict[str, _Entry] = {}
        self._lock = threading.Lock()

    def _key(self, username: str, ip: str) -> str:
        return f"{(username or '').lower()}|{ip or ''}"

    def is_locked(self, username: str, ip: str) -> float:
        """Return remaining lockout seconds (0 if not locked)."""
        now = time.time()
        with self._lock:
            entry = self._data.get(self._key(username, ip))
            if entry and entry.locked_until > now:
                return entry.locked_until - now
        return 0.0

    def record_failure(self, username: str, ip: str) -> None:
        now = time.time()
        with self._lock:
            key = self._key(username, ip)
            entry = self._data.setdefault(key, _Entry())
            entry.failures = [t for t in entry.failures if now - t < WINDOW_SECONDS]
            entry.failures.append(now)
            if len(entry.failures) >= MAX_FAILURES:
                entry.locked_until = now + LOCKOUT_SECONDS
                entry.failures.clear()

    def record_success(self, username: str, ip: str) -> None:
        with self._lock:
            self._data.pop(self._key(username, ip), None)


rate_limiter = LoginRateLimiter()
