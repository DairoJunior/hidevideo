import tempfile
import unittest
from pathlib import Path

from backend.core.job_manager import Job


class TargetedRepository:
    def __init__(self, job):
        self.job = job
        self.claimed = []
        self.completed = []

    def claim_job(self, job_id, worker_id, lease_seconds, allowed_modules=None, worker_class=None):
        self.claimed.append((job_id, worker_id, lease_seconds, allowed_modules, worker_class))
        if self.job is None or self.job.job_id != job_id:
            return None
        job, self.job = self.job, None
        return job

    def renew_lease(self, job_id, worker_id, lease_seconds):
        return True

    def complete_owned(self, job_id, worker_id, **kwargs):
        self.completed.append((job_id, worker_id, kwargs))
        return True

    def block_owned(self, job_id, worker_id, reason_code):
        return True


class Uploads:
    def get(self, upload_id):
        return {"object_key": f"uploads/{upload_id}/source.mp4"}


class Store:
    def __init__(self):
        self.uploaded = []

    def download_file(self, key, destination):
        Path(destination).write_bytes(b"input")

    def put_file(self, key, path):
        self.uploaded.append((key, Path(path).read_bytes()))


class RunPodWorkerRunnerTests(unittest.TestCase):
    def test_run_job_claims_only_the_requested_job(self):
        from backend.workers.runner import WorkerRunner

        job = Job(
            job_id="00000000-0000-0000-0000-000000000020",
            video_id="00000000-0000-0000-0000-000000000010",
            owner_id="00000000-0000-0000-0000-000000000001",
            config={"schema_version": 1, "hide_mode": "hide_video_4"},
        )
        repository = TargetedRepository(job)
        store = Store()

        def pipeline(received_job, source, workspace):
            output = Path(workspace) / "output.mp4"
            output.write_bytes(b"result")
            return output

        with tempfile.TemporaryDirectory() as root:
            runner = WorkerRunner(
                worker_id="runpod-01",
                job_repository=repository,
                upload_repository=Uploads(),
                object_store=store,
                pipeline=pipeline,
                workspace_root=Path(root),
                empty_device_cache=lambda: None,
                worker_class="model-lab",
                allowed_modules=("hide_video_4",),
            )
            self.assertTrue(runner.run_job(job.job_id))

        self.assertEqual(repository.claimed[0][0], job.job_id)
        self.assertEqual(repository.completed[0][0], job.job_id)

    def test_run_job_returns_false_when_requested_job_is_not_pending(self):
        from backend.workers.runner import WorkerRunner

        job = Job(
            job_id="00000000-0000-0000-0000-000000000021",
            video_id="00000000-0000-0000-0000-000000000010",
            owner_id="00000000-0000-0000-0000-000000000001",
            config={"schema_version": 1, "hide_mode": "hide_video_4"},
        )
        repository = TargetedRepository(None)
        with tempfile.TemporaryDirectory() as root:
            runner = WorkerRunner(
                worker_id="runpod-01", job_repository=repository,
                upload_repository=Uploads(), object_store=Store(),
                pipeline=lambda *_: self.fail("pipeline must not run"),
                workspace_root=Path(root), empty_device_cache=lambda: None,
                worker_class="model-lab", allowed_modules=("hide_video_4",),
            )
            self.assertFalse(runner.run_job(job.job_id))


if __name__ == "__main__":
    unittest.main()
