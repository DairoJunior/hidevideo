import tempfile
import time
import unittest
import os
from pathlib import Path
from unittest.mock import patch

from backend.core.job_manager import Job


class FakeJobRepository:
    def __init__(self, job, renew=True):
        self.job = job
        self.renew = renew
        self.completed = []
        self.renewals = 0
        self.progress_calls = []
        self.blocked = []

    def claim_next(self, worker_id, lease_seconds):
        job, self.job = self.job, None
        return job

    def renew_lease(self, job_id, worker_id, lease_seconds):
        self.renewals += 1
        return self.renew

    def complete_owned(self, job_id, worker_id, **artifact):
        self.completed.append((job_id, worker_id))
        self.artifact = artifact
        return True

    def update_progress(self, job_id, worker_id, percent, stage="", message=None):
        self.progress_calls.append((job_id, worker_id, percent, stage))
    def block_owned(self, job_id, worker_id, reason_code):
        self.blocked.append((job_id, worker_id, reason_code))
        return True


class FakeUploadRepository:
    def get(self, upload_id):
        return {"object_key": f"uploads/{upload_id}/source.mp4"}


class FakeObjectStore:
    def __init__(self):
        self.uploaded = []

    def download_file(self, key, destination):
        Path(destination).parent.mkdir(parents=True, exist_ok=True)
        Path(destination).write_bytes(b"input")

    def put_file(self, key, path):
        self.uploaded.append((key, Path(path).read_bytes()))


class WorkerRunnerTests(unittest.TestCase):
    def _job(self):
        return Job(
            job_id="00000000-0000-0000-0000-000000000020",
            video_id="00000000-0000-0000-0000-000000000010",
            owner_id="00000000-0000-0000-0000-000000000001",
            config={"schema_version": 1, "hide_mode": "hide_video_4"},
        )

    def test_claim_download_process_upload_complete_and_cleanup(self):
        from backend.workers.runner import WorkerRunner

        repository = FakeJobRepository(self._job())
        store = FakeObjectStore()
        observed_workspace = []

        def pipeline(job, source, workspace):
            observed_workspace.append(Path(workspace))
            output = Path(workspace) / "output.mp4"
            output.write_bytes(b"result")
            return output

        with tempfile.TemporaryDirectory() as root:
            runner = WorkerRunner(
                worker_id="gpu-a4500-01", job_repository=repository,
                upload_repository=FakeUploadRepository(), object_store=store,
                pipeline=pipeline, workspace_root=Path(root), empty_device_cache=lambda: None,
            )
            self.assertTrue(runner.run_once())
            self.assertFalse(observed_workspace[0].exists())

        self.assertEqual(repository.completed, [(self._job().job_id, "gpu-a4500-01")])
        self.assertEqual(store.uploaded[0][1], b"result")
        self.assertIn("/attempt-0/output.mp4", store.uploaded[0][0])

    def test_lost_lease_cancels_before_pipeline(self):
        from backend.workers.runner import WorkerRunner, LeaseLost

        repository = FakeJobRepository(self._job(), renew=False)
        with tempfile.TemporaryDirectory() as root:
            runner = WorkerRunner(
                worker_id="gpu-a4500-02", job_repository=repository,
                upload_repository=FakeUploadRepository(), object_store=FakeObjectStore(),
                pipeline=lambda *_: self.fail("pipeline must not run after lease loss"),
                workspace_root=Path(root), empty_device_cache=lambda: None,
            )
            with self.assertRaises(LeaseLost):
                runner.run_once()
            self.assertEqual(list(Path(root).iterdir()), [])

    def test_heartbeat_renews_lease_during_processing(self):
        from backend.workers.runner import WorkerRunner

        repository = FakeJobRepository(self._job())

        def slow_pipeline(job, source, workspace):
            time.sleep(0.05)
            output = Path(workspace) / "output.mp4"
            output.write_bytes(b"result")
            return output

        with tempfile.TemporaryDirectory() as root:
            runner = WorkerRunner(
                worker_id="gpu-a4500-01", job_repository=repository,
                upload_repository=FakeUploadRepository(), object_store=FakeObjectStore(),
                pipeline=slow_pipeline, workspace_root=Path(root),
                empty_device_cache=lambda: None, heartbeat_seconds=0.01,
            )
            runner.run_once()

        self.assertGreaterEqual(repository.renewals, 2)

    def test_pipeline_result_payload_is_persisted_with_artifact(self):
        from backend.workers.runner import WorkerRunner

        repository = FakeJobRepository(self._job())

        def image_pipeline(job, source, workspace):
            output = Path(workspace) / "output.png"
            output.write_bytes(b"image-result")
            return {"output_path": str(output), "is_image": True, "score": 0.9}

        with tempfile.TemporaryDirectory() as root:
            WorkerRunner(
                worker_id="gpu-a4500-01", job_repository=repository,
                upload_repository=FakeUploadRepository(), object_store=FakeObjectStore(),
                pipeline=image_pipeline, workspace_root=Path(root), empty_device_cache=lambda: None,
            ).run_once()

        self.assertTrue(repository.artifact["payload"]["is_image"])
        self.assertEqual(repository.artifact["payload"]["score"], 0.9)
        self.assertEqual(repository.artifact["payload"]["schema_version"], 1)

    def test_defensive_block_is_terminal_without_output_artifact(self):
        from backend.workers.runner import WorkerRunner

        repository = FakeJobRepository(self._job())
        store = FakeObjectStore()

        with tempfile.TemporaryDirectory() as root:
            result = WorkerRunner(
                worker_id="gpu-a4500-01", job_repository=repository,
                upload_repository=FakeUploadRepository(), object_store=store,
                pipeline=lambda *_: {
                    "terminal_state": "blocked",
                    "reason_code": "content_policy_blocked",
                },
                workspace_root=Path(root), empty_device_cache=lambda: None,
            ).run_once()

        self.assertTrue(result)
        self.assertEqual(
            repository.blocked,
            [(self._job().job_id, "gpu-a4500-01", "content_policy_blocked")],
        )
        self.assertEqual(store.uploaded, [])

    def test_worker_configures_shared_model_cache_before_loading_pipeline(self):
        from backend.workers.runner import _configure_worker_environment

        with tempfile.TemporaryDirectory() as model_root, patch.dict(
            os.environ,
            {"ADVERSARIAL_VIDEO_MODEL_DIR": model_root},
            clear=False,
        ):
            os.environ.pop("TORCH_HOME", None)
            _configure_worker_environment(2)

            self.assertEqual(os.environ["CUDA_VISIBLE_DEVICES"], "2")
            self.assertEqual(
                os.environ["TORCH_HOME"], str(Path(model_root).resolve() / "torch")
            )

    def test_distributed_pipeline_forwards_progress_sink_to_orchestrator(self):
        from backend.workers.runner import _run_job_pipeline

        job = self._job()
        observed = {}
        sentinel_sink = object()

        def pipeline_runner(received_job, source, **kwargs):
            observed.update(kwargs)
            return {"output_path": "/tmp/result.mp4"}

        result = _run_job_pipeline(
            job, Path("/tmp/input.mp4"), Path("/tmp/work"),
            pipeline_runner, progress_sink=sentinel_sink,
        )

        # The orchestrator no longer takes a `manage_job_lifecycle` flag —
        # progress is always recorded through whatever sink the worker passes.
        self.assertNotIn("manage_job_lifecycle", observed)
        self.assertIs(observed["progress_sink"], sentinel_sink)
        self.assertEqual(result["output_path"], "/tmp/result.mp4")

    def test_lease_progress_sink_writes_progress_but_not_completion(self):
        """Fixes the split-brain where distributed jobs showed 0% then 100%
        with nothing in between: the worker's progress sink must actually
        write progress. Completion/failure stay the responsibility of
        ``WorkerRunner.run_once`` (it needs the uploaded result's object key
        and checksum, which don't exist until after the pipeline returns), so
        the sink leaves those as no-ops rather than racing with it.
        """
        from backend.workers.runner import PostgresLeaseProgressSink

        job = self._job()
        repository = FakeJobRepository(job)
        sink = PostgresLeaseProgressSink(repository, "worker-1")

        sink.progress(job.job_id, 42, "Perturbing frames")
        sink.completed(job.job_id, {"ok": True})
        sink.failed(job.job_id, "boom")

        self.assertEqual(
            repository.progress_calls,
            [(job.job_id, "worker-1", 42, "Perturbing frames")],
        )
        self.assertEqual(repository.completed, [])


if __name__ == "__main__":
    unittest.main()
