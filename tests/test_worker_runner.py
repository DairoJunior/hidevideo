import tempfile
import time
import unittest
import os
import threading
from pathlib import Path
from unittest.mock import patch

from backend.core.job_manager import Job


class FakeJobRepository:
    def __init__(self, job, renew=True):
        self.job = job
        self.renew = renew
        self.completed = []
        self.renewals = 0
        self.blocked = []

    def claim_next(self, worker_id, lease_seconds, **filters):
        self.claim_filters = filters
        job, self.job = self.job, None
        return job

    def renew_lease(self, job_id, worker_id, lease_seconds):
        self.renewals += 1
        return self.renew

    def complete_owned(self, job_id, worker_id, **artifact):
        self.completed.append((job_id, worker_id))
        self.artifact = artifact
        return True

    def block_owned(self, job_id, worker_id, reason_code):
        self.blocked.append((job_id, worker_id, reason_code))
        return True


class FakeUploadRepository:
    def __init__(self, records=None):
        self.records = records

    def get(self, upload_id):
        if self.records is not None:
            return self.records.get(upload_id)
        return {"object_key": f"uploads/{upload_id}/source.mp4"}


class FakeObjectStore:
    def __init__(self):
        self.uploaded = []
        self.downloaded = []

    def download_file(self, key, destination):
        self.downloaded.append((key, Path(destination)))
        Path(destination).parent.mkdir(parents=True, exist_ok=True)
        Path(destination).write_bytes(b"input")

    def put_file(self, key, path):
        self.uploaded.append((key, Path(path).read_bytes()))


class WorkerRunnerTests(unittest.TestCase):
    def _hv7_job(self):
        job = self._job()
        job.config = {
            "hide_mode": "hide_video_7",
            "hv7_audio_upload_id": "00000000-0000-0000-0000-000000000011",
            "_hv7_audio_path": "/stale/previous-attempt.mp3",
        }
        return job

    def _hv7_uploads(self, job, **audio_changes):
        return FakeUploadRepository({
            job.video_id: {"object_key": "primary.mp4"},
            job.config["hv7_audio_upload_id"]: {
                "object_key": "secondary.mp3", "owner_id": job.owner_id,
                "state": "available", "kind": "audio", "filename": "overlay.mp3",
                **audio_changes,
            },
        })

    def test_hv7_downloads_both_inputs_and_cleans_private_path_on_retry(self):
        from backend.workers.runner import WorkerRunner

        job = self._hv7_job()
        repository = FakeJobRepository(job)
        store = FakeObjectStore()
        observed = []

        def pipeline(received, source, workspace):
            audio = Path(received.config["_hv7_audio_path"])
            self.assertEqual(audio, workspace / "hide-audio.mp3")
            self.assertEqual(source.read_bytes(), b"input")
            self.assertEqual(audio.read_bytes(), b"input")
            self.assertEqual(set(workspace.iterdir()), {source, audio})
            observed.append(audio)
            output = workspace / "output.mp4"
            output.write_bytes(b"result")
            return output

        with tempfile.TemporaryDirectory() as root:
            runner = WorkerRunner(
                worker_id="cpu-video-1", job_repository=repository,
                upload_repository=self._hv7_uploads(job), object_store=store,
                pipeline=pipeline, workspace_root=Path(root),
            )
            for attempt in range(2):
                job.attempt_count = attempt
                repository.job = job
                self.assertTrue(runner.run_once())
                self.assertNotIn("_hv7_audio_path", job.config)
                self.assertFalse(observed[-1].exists())
                self.assertEqual(list(Path(root).iterdir()), [])
        self.assertEqual([key for key, _ in store.downloaded], [
            "primary.mp4", "secondary.mp3", "primary.mp4", "secondary.mp3",
        ])

    def test_hv7_missing_or_unowned_secondary_fails_before_pipeline(self):
        from backend.workers.runner import WorkerRunner

        for changes in ({"object_key": None}, {"owner_id": "another-user"}, {"state": "deleted"}):
            with self.subTest(changes=changes), tempfile.TemporaryDirectory() as root:
                job = self._hv7_job()
                runner = WorkerRunner(
                    worker_id="cpu-video-1", job_repository=FakeJobRepository(job),
                    upload_repository=self._hv7_uploads(job, **changes),
                    object_store=FakeObjectStore(),
                    pipeline=lambda *_: self.fail("pipeline must not run without an owned MP3"),
                    workspace_root=Path(root),
                )
                with self.assertRaisesRegex(FileNotFoundError, "hv7_secondary_audio_missing"):
                    runner.run_once()
                self.assertNotIn("_hv7_audio_path", job.config)
                self.assertEqual(list(Path(root).iterdir()), [])

    def test_hv7_pipeline_failure_removes_secondary_and_private_config(self):
        from backend.workers.runner import WorkerRunner

        job = self._hv7_job()
        observed = []

        def pipeline(received, *_):
            observed.append(Path(received.config["_hv7_audio_path"]))
            raise RuntimeError("pipeline failed")

        with tempfile.TemporaryDirectory() as root:
            runner = WorkerRunner(
                worker_id="cpu-video-1", job_repository=FakeJobRepository(job),
                upload_repository=self._hv7_uploads(job), object_store=FakeObjectStore(),
                pipeline=pipeline, workspace_root=Path(root),
            )
            with self.assertRaisesRegex(RuntimeError, "pipeline failed"):
                runner.run_once()
            self.assertNotIn("_hv7_audio_path", job.config)
            self.assertFalse(observed[0].exists())
            self.assertEqual(list(Path(root).iterdir()), [])

    def test_hv7_retry_uses_fresh_workspace_beside_crash_leftovers(self):
        from backend.workers.runner import WorkerRunner

        job = self._hv7_job()
        with tempfile.TemporaryDirectory() as root:
            stale_workspace = Path(root) / job.job_id
            stale_workspace.mkdir()
            stale_audio = stale_workspace / "hide-audio.mp3"
            stale_audio.write_bytes(b"old attempt")
            job.config["_hv7_audio_path"] = str(stale_audio)

            def pipeline(received, source, workspace):
                self.assertNotEqual(workspace, stale_workspace)
                self.assertEqual(received.job_dir, workspace)
                self.assertEqual(Path(received.config["_hv7_audio_path"]).read_bytes(), b"input")
                output = workspace / "output.mp4"
                output.write_bytes(b"result")
                return output

            runner = WorkerRunner(
                worker_id="cpu-video-1", job_repository=FakeJobRepository(job),
                upload_repository=self._hv7_uploads(job), object_store=FakeObjectStore(),
                pipeline=pipeline, workspace_root=Path(root),
            )
            self.assertTrue(runner.run_once())
            self.assertEqual(stale_audio.read_bytes(), b"old attempt")
            self.assertEqual(list(Path(root).iterdir()), [stale_workspace])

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

    def test_hv7_worker_stages_secondary_mp3_inside_workspace(self):
        from backend.workers.runner import WorkerRunner

        job = Job(
            job_id="00000000-0000-0000-0000-000000000021",
            video_id="00000000-0000-0000-0000-000000000010",
            owner_id="00000000-0000-0000-0000-000000000001",
            config={
                "hide_mode": "hide_video_7",
                "hv7_audio_upload_id": "00000000-0000-0000-0000-000000000011",
            },
        )
        repository = FakeJobRepository(job)
        uploads = FakeUploadRepository({
            job.video_id: {"object_key": "primary.mp4"},
            job.config["hv7_audio_upload_id"]: {"object_key": "secondary.mp3"},
        })
        store = FakeObjectStore()
        observed = {}

        def pipeline(received, _source, workspace):
            observed["audio"] = Path(received.config["_hv7_audio_path"])
            observed["workspace"] = Path(workspace)
            output = Path(workspace) / "output.mp4"
            output.write_bytes(b"result")
            return output

        with tempfile.TemporaryDirectory() as root:
            runner = WorkerRunner(
                worker_id="cpu-video-1", job_repository=repository,
                upload_repository=uploads, object_store=store,
                pipeline=pipeline, workspace_root=Path(root),
                empty_device_cache=lambda: None,
            )
            self.assertTrue(runner.run_once())

        self.assertEqual([item[0] for item in store.downloaded], ["primary.mp4", "secondary.mp3"])
        self.assertEqual(observed["audio"].name, "hide-audio.mp3")
        self.assertEqual(observed["audio"].parent, observed["workspace"])

    def test_hv7_missing_secondary_object_fails_before_pipeline(self):
        from backend.workers.runner import WorkerRunner

        job = Job(
            job_id="00000000-0000-0000-0000-000000000022",
            video_id="00000000-0000-0000-0000-000000000010",
            config={"hide_mode": "hide_video_7", "hv7_audio_upload_id": "audio-missing"},
        )
        uploads = FakeUploadRepository({job.video_id: {"object_key": "primary.mp4"}})

        with tempfile.TemporaryDirectory() as root:
            runner = WorkerRunner(
                worker_id="cpu-video-2", job_repository=FakeJobRepository(job),
                upload_repository=uploads, object_store=FakeObjectStore(),
                pipeline=lambda *_: self.fail("pipeline must not run without the MP3"),
                workspace_root=Path(root), empty_device_cache=lambda: None,
            )
            with self.assertRaisesRegex(FileNotFoundError, "hv7_secondary_audio_missing"):
                runner.run_once()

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

    def test_gpu_video_configures_cuda_visibility_and_shared_model_cache(self):
        from backend.workers.runner import _configure_worker_environment

        with tempfile.TemporaryDirectory() as model_root, patch.dict(
            os.environ, {"ADVERSARIAL_VIDEO_MODEL_DIR": model_root}, clear=False,
        ):
            os.environ.pop("TORCH_HOME", None)
            _configure_worker_environment(3, "gpu-video")
            self.assertEqual(os.environ["CUDA_VISIBLE_DEVICES"], "3")
            self.assertEqual(
                os.environ["TORCH_HOME"], str(Path(model_root).resolve() / "torch")
            )

    def test_cpu_video_clears_cuda_visibility_without_preparing_models(self):
        from backend.workers.runner import _configure_worker_environment

        with patch.dict(os.environ, {"CUDA_VISIBLE_DEVICES": "3"}, clear=False), patch(
            "backend.core.model_paths.configure_model_environment"
        ) as configure_models:
            _configure_worker_environment(0, "cpu-video")
            self.assertNotIn("CUDA_VISIBLE_DEVICES", os.environ)
            configure_models.assert_not_called()

    def test_cli_accepts_gpu_video_with_explicit_device(self):
        from backend.workers import cli

        with patch.object(cli, "validate_environment"), patch.object(
            cli, "run_worker"
        ) as run_worker, patch.object(cli.signal, "signal"), patch(
            "sys.argv", [
                "worker", "--worker-id", "gpu-video-1", "--worker-class",
                "gpu-video", "--device-index", "3",
            ],
        ):
            cli.main()

        worker_id, device_index, stop_event, worker_class = run_worker.call_args.args
        self.assertEqual((worker_id, device_index, worker_class), ("gpu-video-1", 3, "gpu-video"))
        self.assertFalse(stop_event.is_set())

    def _run_startup_worker(self, worker_class, readiness):
        from backend.workers import runner as worker_module

        job = self._job()
        job.config["hide_mode"] = "hide_video_2" if worker_class == "gpu-video" else "hide_video_4"
        repository = FakeJobRepository(job)
        store = FakeObjectStore()
        stop = threading.Event()
        observed = []
        runner_type = worker_module.WorkerRunner

        def make_runner(**kwargs):
            worker = runner_type(**kwargs, workspace_root=root)
            observed.append(worker)
            return worker

        def pipeline(received_job, source, workspace):
            stop.set()
            self.assertEqual(os.environ.get("CUDA_VISIBLE_DEVICES"), "3")
            self.assertEqual(
                os.environ.get("HIDEVIDEO_GPU_ACCELERATION"),
                "1" if worker_class == "gpu-video" else None,
            )
            output = workspace / "output.mp4"
            output.write_bytes(b"result")
            return output

        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, clear=False), patch(
            "backend.persistence.database.get_database", return_value=object(),
        ), patch(
            "backend.storage.job_repository.PostgresJobRepository", return_value=repository,
        ), patch(
            "backend.storage.upload_repository.UploadRepository", return_value=FakeUploadRepository(),
        ), patch(
            "backend.storage.object_store.ObjectStore.from_environment", return_value=store,
        ), patch(
            "backend.core.model_paths.configure_model_environment",
        ), patch(
            "backend.core.device.empty_cache",
        ), patch(
            "backend.models.artifact_repository.PostgresModelRepository",
        ), patch(
            "backend.models.worker_readiness.prepare_worker_models", return_value=readiness,
        ) as prepare, patch.object(
            worker_module, "WorkerRunner", side_effect=make_runner,
        ), patch.object(worker_module, "_run_job_pipeline", side_effect=pipeline), patch.object(
            stop, "wait", side_effect=lambda _timeout: stop.set(),
        ):
            worker_module.run_worker("startup-worker", 3, stop, worker_class)
        return repository, store, observed, prepare

    def test_gpu_video_runs_without_model_release_readiness(self):
        from backend.models.worker_readiness import WorkerReadiness

        repository, store, workers, prepare = self._run_startup_worker(
            "gpu-video", WorkerReadiness("blocked", errors=("active_release_mismatch",)),
        )

        self.assertEqual(repository.completed, [(self._job().job_id, "startup-worker")])
        self.assertEqual(store.uploaded[0][1], b"result")
        self.assertIsNone(workers[0].readiness)
        self.assertEqual(repository.claim_filters, {
            "allowed_modules": ("hide_video_2", "hide_video_7"),
            "worker_class": "gpu-video",
        })
        prepare.assert_not_called()

    def test_model_lab_blocks_before_claiming_when_models_are_not_ready(self):
        from backend.models.worker_readiness import WorkerReadiness

        repository, store, workers, prepare = self._run_startup_worker(
            "model-lab", WorkerReadiness("blocked", errors=("active_release_mismatch",)),
        )

        self.assertIsNotNone(repository.job)
        self.assertEqual(workers, [])
        self.assertEqual(store.downloaded, [])
        prepare.assert_called_once()

    def test_model_lab_runs_after_model_readiness(self):
        from backend.models.worker_readiness import WorkerReadiness

        readiness = WorkerReadiness("ready", release="active-release")
        repository, store, workers, prepare = self._run_startup_worker("model-lab", readiness)

        self.assertEqual(repository.completed, [(self._job().job_id, "startup-worker")])
        self.assertEqual(store.uploaded[0][1], b"result")
        self.assertIs(workers[0].readiness, readiness)
        prepare.assert_called_once()

    def test_distributed_pipeline_does_not_mutate_legacy_job_lifecycle(self):
        from backend.workers.runner import _run_job_pipeline

        job = self._job()
        observed = {}

        def pipeline_runner(received_job, source, **kwargs):
            observed.update(kwargs)
            return {"output_path": "/tmp/result.mp4"}

        result = _run_job_pipeline(
            job, Path("/tmp/input.mp4"), Path("/tmp/work"), pipeline_runner
        )

        self.assertFalse(observed["manage_job_lifecycle"])
        self.assertEqual(result["output_path"], "/tmp/result.mp4")

    def test_distributed_pipeline_persists_progress_callbacks(self):
        from backend.workers.runner import _run_job_pipeline

        job = self._job()
        observed = {}

        def pipeline_runner(received_job, source, **kwargs):
            observed.update(kwargs)
            kwargs["progress_callback"](42, "Encoding video")
            return {"output_path": "/tmp/result.mp4"}

        with patch("backend.core.job_manager.job_manager.update_progress") as update:
            _run_job_pipeline(
                job, Path("/tmp/input.mp4"), Path("/tmp/work"), pipeline_runner
            )

        self.assertIn("progress_callback", observed)
        update.assert_called_once_with(
            job.job_id, percent=42, stage="Encoding video"
        )


if __name__ == "__main__":
    unittest.main()
