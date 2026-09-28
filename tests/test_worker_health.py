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

    def test_gpu_container_bootstrap_supervises_api_tunnel_and_private_worker(self):
        from pathlib import Path
        script = Path("deploy/gpu-container-start.sh").read_text(encoding="utf-8")
        self.assertIn("/var/lib/hidevideo/worker.env", script)
        self.assertIn("backend.workers.cli", script)
        self.assertIn("cloudflared tunnel", script)
        self.assertIn("backend.main:app", script)
        self.assertIn("wait -n", script)
        self.assertIn("trap shutdown", script)
        worker_command = script.split("backend.workers.cli", 1)[0].rsplit("runuser", 1)[-1]
        self.assertNotIn("--host", worker_command)
        self.assertNotIn("--port", worker_command)

    def test_container_workers_are_explicitly_scoped_by_capability(self):
        from pathlib import Path

        gpu = Path("deploy/systemd/hidevideo-gpu-worker-container.service").read_text(encoding="utf-8")
        cpu = Path("deploy/systemd/hidevideo-cpu-worker-container@.service").read_text(encoding="utf-8")
        installer = Path("deploy/install-container-worker.sh").read_text(encoding="utf-8")

        self.assertIn("--worker-class model-lab", gpu)
        self.assertIn("--worker-class %i", cpu)
        self.assertNotIn("--gpus", cpu)
        self.assertIn("hidevideo-cpu-worker-container@.service", installer)


if __name__ == "__main__":
    unittest.main()
