"""Cached database readiness used to fail closed into maintenance mode."""

import time

MESSAGE = "Estamos em manutenção de segurança. Tente novamente em alguns minutos."


def is_maintenance_exempt(path: str) -> bool:
    return path in {"/health/live", "/health/ready"}


class MaintenanceController:
    message = MESSAGE

    def __init__(self, database, cache_seconds: float = 5.0):
        self.database = database
        self.cache_seconds = cache_seconds
        self._checked_at = 0.0
        self._active = True

    def readiness(self):
        now = time.monotonic()
        if now - self._checked_at >= self.cache_seconds:
            self._active = not self.database.check_ready().ready
            self._checked_at = now
        return not self._active

    def active(self) -> bool:
        return not self.readiness()
