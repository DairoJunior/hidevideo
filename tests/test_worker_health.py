import asyncio
import unittest

from fastapi import HTTPException
from backend.auth.dependencies import require_admin
from backend.auth.models import User


class FakeWorkerRepository:
    def worker_status(self):
        return {"pending_jobs": 2, "workers": [{"worker_id": "gpu-a4500-01", "active_jobs": 1}]}


class WorkerHealthTests(unittest.TestCase):
    def _user(self, role):
        return User(id="u1", username="user", password_hash="x", role=role)

    def test_non_admin_cannot_read_worker_state(self):
        with self.assertRaises(HTTPException) as raised:
            require_admin(self._user("user"))
        self.assertEqual(raised.exception.status_code, 403)

    def test_admin_sees_sanitized_queue_and_worker_state(self):
        from backend.api.routes_workers import get_workers

        response = asyncio.run(get_workers(
            repository=FakeWorkerRepository(), _admin=require_admin(self._user("admin"))
        ))
        self.assertEqual(response["pending_jobs"], 2)
        self.assertEqual(response["workers"][0]["worker_id"], "gpu-a4500-01")

    def test_systemd_unit_has_restart_limits_and_no_public_listener(self):
        from pathlib import Path
        unit = Path("deploy/systemd/hidevideo-worker.service").read_text(encoding="utf-8")
        self.assertIn("Restart=on-failure", unit)
        self.assertIn("EnvironmentFile=/opt/hidevideo/.env", unit)
        self.assertIn("MemoryMax=", unit)
        self.assertNotIn("--host", unit)
        self.assertNotIn("--port", unit)


if __name__ == "__main__":
    unittest.main()
