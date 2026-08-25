import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import MagicMock, patch

# The @beam.task_queue decorators run at import time and reach for a Beam
# auth context if none exists; a dummy token skips that (see beta9/config.py
# get_config_context) without needing real Beam credentials to import this
# module in tests.
os.environ.setdefault("BEAM_TOKEN", "test-token-for-unit-tests")

# beam-client is an optional, deploy-only dependency (see
# engine/requirements-beam.txt) — it is deliberately NOT in requirements.txt,
# so it is absent from the runtime container image and from CI. Skip rather
# than error there, so a missing optional dep can't turn into a red build.
try:
    from engine import beam_app

    BEAM_AVAILABLE = True
except ImportError:  # pragma: no cover - depends on the environment
    beam_app = None
    BEAM_AVAILABLE = False

from engine.jobs import Job  # noqa: E402


def setUpModule():
    if not BEAM_AVAILABLE:
        raise unittest.SkipTest("beam-client not installed (engine/requirements-beam.txt)")


class _RecordingHandler(BaseHTTPRequestHandler):
    received = []

    def do_POST(self):
        length = int(self.headers["Content-Length"])
        body = json.loads(self.rfile.read(length))
        _RecordingHandler.received.append((self.path, dict(self.headers), body))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *_args):
        pass


class HttpCallbackProgressSinkTests(unittest.TestCase):
    def setUp(self):
        _RecordingHandler.received = []
        self.server = HTTPServer(("127.0.0.1", 0), _RecordingHandler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.sink = beam_app.HttpCallbackProgressSink(
            base_url=f"http://127.0.0.1:{self.port}", token="secret-abc", worker_id="beam-cuda-1",
        )

    def tearDown(self):
        self.server.shutdown()
        self.thread.join(timeout=2)
        self.server.server_close()

    def test_progress_posts_clamped_percent_with_bearer_auth(self):
        self.sink.progress("job-1", 142, "Perturbing frames")  # deliberately out of range

        path, headers, body = _RecordingHandler.received[0]
        self.assertEqual(path, "/internal/jobs/job-1/progress")
        self.assertEqual(headers.get("Authorization"), "Bearer secret-abc")
        self.assertEqual(body, {"worker_id": "beam-cuda-1", "percent": 100, "stage": "Perturbing frames"})

    def test_report_completion_posts_object_key_and_checksum(self):
        self.sink.report_completion(
            "job-1", object_key="results/o/j/attempt-0/output.mp4",
            byte_size=1234, checksum="deadbeef", payload={"schema_version": 1},
        )

        path, _headers, body = _RecordingHandler.received[0]
        self.assertEqual(path, "/internal/jobs/job-1/complete")
        self.assertEqual(body["object_key"], "results/o/j/attempt-0/output.mp4")
        self.assertEqual(body["checksum"], "deadbeef")
        self.assertEqual(body["payload"], {"schema_version": 1})

    def test_report_failure_posts_truncated_error(self):
        self.sink.report_failure("job-2", "boom")

        path, _headers, body = _RecordingHandler.received[0]
        self.assertEqual(path, "/internal/jobs/job-2/fail")
        self.assertEqual(body["error"], "boom")

    def test_completed_and_failed_are_noops_result_only_from_report_methods(self):
        # completed()/failed() exist to satisfy the ProgressSink protocol but
        # must not themselves post anything — real completion needs the R2
        # object key/checksum, which only _run_job has, via report_completion.
        self.sink.completed("job-3", {"ok": True})
        self.sink.failed("job-3", "irrelevant")
        self.assertEqual(_RecordingHandler.received, [])

    def test_dropped_callback_does_not_raise(self):
        self.server.shutdown()
        self.thread.join(timeout=2)
        self.server.server_close()  # actually release the port -> fast ECONNREFUSED
        # Best-effort: a worker whose callback fails must not crash the job.
        self.sink.progress("job-4", 10, "still running")


class OutputPathTests(unittest.TestCase):
    def test_video_modes_use_output_video_key(self):
        job = Job(job_id="j", video_id="v", owner_id="o", config={"hide_mode": "hide_video_1"})
        self.assertEqual(beam_app._output_path(job, {"output_video": "/tmp/x.mp4"}), Path("/tmp/x.mp4"))

    def test_image_modes_use_output_image_key(self):
        job = Job(job_id="j", video_id="v", owner_id="o", config={"hide_mode": "hide_image_2"})
        self.assertEqual(beam_app._output_path(job, {"output_image": "/tmp/x.png"}), Path("/tmp/x.png"))

    def test_missing_key_falls_back_to_job_dir_convention(self):
        job = Job(job_id="j", video_id="v", owner_id="o", config={"hide_mode": "hide_image_1"})
        self.assertEqual(beam_app._output_path(job, {}), job.output_image_path)

        job2 = Job(job_id="j2", video_id="v", owner_id="o", config={"hide_mode": "hide_video_2"})
        self.assertEqual(beam_app._output_path(job2, {}), job2.output_video_path)


class PoolModulesTests(unittest.TestCase):
    def test_every_hide_mode_is_routed_to_exactly_one_pool(self):
        all_modes = {
            "hide_video_1", "hide_video_2", "hide_video_3", "hide_video_4",
            "hide_image_1", "hide_image_2",
        }
        routed = set()
        for pool, modules in beam_app.POOL_MODULES.items():
            overlap = routed & set(modules)
            self.assertFalse(overlap, f"{overlap} routed to more than one pool")
            routed |= set(modules)
        self.assertTrue(all_modes <= routed, f"unrouted modes: {all_modes - routed}")

    def test_gpu_intensive_modes_are_not_in_the_cpu_pool(self):
        self.assertNotIn("hide_video_1", beam_app.POOL_MODULES["cpu"])
        self.assertNotIn("hide_video_3", beam_app.POOL_MODULES["cpu"])
        self.assertNotIn("hide_video_4", beam_app.POOL_MODULES["cpu"])


# on_start now reports readiness over HTTP, so it reads the same callback
# environment the progress and validation callbacks read — and indexes it, so a
# deploy missing any one of them fails the gate rather than starting a container
# that can never say what it is running. The release is indexed for a second
# reason: with a default it arrives at the gate as `active_release_mismatch`,
# which is what a wrong-weights image looks like.
_CALLBACK_ENV = {
    "HIDEVIDEO_API_BASE_URL": "http://127.0.0.1:9",
    "HIDEVIDEO_INTERNAL_API_TOKEN": "secret-abc",
    "HIDEVIDEO_MODEL_RELEASE": "2026.08.22.1",
}


class OnStartTests(unittest.TestCase):
    @patch.dict(os.environ, _CALLBACK_ENV)
    def test_readiness_gate_passes_the_pools_module_subset(self):
        fake_store = MagicMock()
        fake_readiness = MagicMock(ready=True, errors=())

        with patch.object(beam_app.ObjectStore, "from_environment", return_value=fake_store), \
             patch.object(beam_app, "prepare_worker_models", return_value=fake_readiness) as prep:
            result = beam_app.on_start_whisper()

        _args, kwargs = prep.call_args
        self.assertEqual(kwargs["modules"], beam_app.POOL_MODULES["whisper"])
        self.assertIs(kwargs["object_store"], fake_store)
        # The gate reports to the control plane rather than writing Postgres or
        # dropping the reports: see engine/models/readiness_reporter.py.
        self.assertIsInstance(kwargs["model_repository"], beam_app.HttpModelRepository)
        self.assertEqual(result["pool"], "whisper")

    @patch.dict(os.environ, _CALLBACK_ENV)
    def test_blocked_readiness_raises_instead_of_letting_the_container_claim_tasks(self):
        with patch.object(beam_app.ObjectStore, "from_environment", return_value=MagicMock()), \
             patch.object(beam_app, "prepare_worker_models", return_value=MagicMock(ready=False, errors=("boom",))):
            with self.assertRaises(RuntimeError):
                beam_app.on_start_cpu()

    def test_a_missing_callback_environment_stops_the_container_starting(self):
        # A container that cannot reach the control plane's readiness route is
        # one whose weights nobody can audit; the gate fails on the missing
        # variable rather than falling back to reporting nothing.
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(beam_app.ObjectStore, "from_environment", return_value=MagicMock()):
            with self.assertRaises(KeyError):
                beam_app.on_start_cuda()


    def test_a_missing_release_stops_the_container_starting(self):
        # Separately from the two above, because this one used to default to ""
        # and so failed the gate as a release mismatch instead — sending whoever
        # read the logs to rebuild an image that was correct.
        environment = {k: v for k, v in _CALLBACK_ENV.items() if k != "HIDEVIDEO_MODEL_RELEASE"}
        with patch.dict(os.environ, environment, clear=True), \
             patch.object(beam_app.ObjectStore, "from_environment", return_value=MagicMock()):
            with self.assertRaises(KeyError) as raised:
                beam_app.on_start_cuda()
        self.assertIn("HIDEVIDEO_MODEL_RELEASE", str(raised.exception))


class TaskQueueDefinitionTests(unittest.TestCase):
    def test_three_pools_are_defined_as_beam_task_queues(self):
        for name in ("process_cpu", "process_cuda", "process_whisper"):
            self.assertTrue(hasattr(beam_app, name), f"missing {name}")


if __name__ == "__main__":
    unittest.main()
