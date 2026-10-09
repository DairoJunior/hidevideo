import json
import unittest
from unittest.mock import Mock, patch


class RunPodDispatcherTests(unittest.TestCase):
    def test_worker_class_maps_video_modules_to_gpu_video(self):
        from backend.runpod.dispatcher import worker_class_for_module

        self.assertEqual(worker_class_for_module("hide_video_2"), "gpu-video")
        self.assertEqual(worker_class_for_module("hide_video_7"), "gpu-video")
        self.assertEqual(worker_class_for_module("hide_video_4"), "model-lab")

    def test_claim_round_trips_and_rejects_wrong_job(self):
        from backend.runpod.bridge import make_claim, verify_claim

        token = make_claim("secret", "job-1", "gpu-video")
        claim = verify_claim("secret", token, "job-1")
        self.assertEqual(claim["worker_class"], "gpu-video")
        self.assertIsNone(verify_claim("secret", token, "job-2"))

    def test_disabled_dispatch_does_not_send_request(self):
        from backend.runpod.dispatcher import RunPodDispatcher

        with patch("backend.runpod.dispatcher.requests.post") as post:
            result = RunPodDispatcher({}).submit("job-1", "gpu-video")
        self.assertFalse(result.submitted)
        self.assertEqual(result.error_code, "disabled")
        post.assert_not_called()

    def test_successful_submission_returns_request_id(self):
        from backend.runpod.dispatcher import RunPodDispatcher

        response = Mock(status_code=200)
        response.json.return_value = {"id": "request-1"}
        response.raise_for_status.return_value = None
        env = {
            "RUNPOD_ENDPOINT_ID": "endpoint-1",
            "RUNPOD_API_KEY": "secret-key",
            "RUNPOD_BRIDGE_URL": "https://app.example",
            "RUNPOD_BRIDGE_SIGNING_SECRET": "bridge-secret",
        }
        with patch("backend.runpod.dispatcher.requests.post", return_value=response) as post:
            result = RunPodDispatcher(env).submit("job-1", "gpu-video")
        self.assertTrue(result.submitted)
        self.assertEqual(result.request_id, "request-1")
        payload = post.call_args.kwargs["json"]["input"]
        self.assertEqual(payload["job_id"], "job-1")
        self.assertEqual(payload["worker_class"], "gpu-video")
        self.assertEqual(payload["bridge_url"], "https://app.example")
        self.assertNotIn("secret-key", json.dumps(payload))

    def test_large_file_uses_large_endpoint(self):
        from backend.runpod.dispatcher import RunPodDispatcher

        response = Mock(status_code=200)
        response.json.return_value = {"id": "request-large"}
        response.raise_for_status.return_value = None
        env = {
            "RUNPOD_ENDPOINT_ID": "endpoint-small",
            "RUNPOD_LARGE_ENDPOINT_ID": "endpoint-large",
            "RUNPOD_LARGE_FILE_THRESHOLD_BYTES": str(100 * 1024 * 1024),
            "RUNPOD_API_KEY": "secret-key",
        }
        with patch("backend.runpod.dispatcher.requests.post", return_value=response) as post:
            result = RunPodDispatcher(env).submit(
                "job-large", "gpu-video", file_size_bytes=100 * 1024 * 1024 + 1
            )
        self.assertTrue(result.submitted)
        self.assertIn("/endpoint-large/run", post.call_args.args[0])

    def test_small_file_keeps_default_endpoint(self):
        from backend.runpod.dispatcher import RunPodDispatcher

        response = Mock(status_code=200)
        response.json.return_value = {"id": "request-small"}
        response.raise_for_status.return_value = None
        env = {
            "RUNPOD_ENDPOINT_ID": "endpoint-small",
            "RUNPOD_LARGE_ENDPOINT_ID": "endpoint-large",
            "RUNPOD_API_KEY": "secret-key",
        }
        with patch("backend.runpod.dispatcher.requests.post", return_value=response) as post:
            result = RunPodDispatcher(env).submit("job-small", "gpu-video", file_size_bytes=100)
        self.assertTrue(result.submitted)
        self.assertIn("/endpoint-small/run", post.call_args.args[0])

    def test_timeout_is_reported_after_bounded_retries(self):
        from backend.runpod.dispatcher import RunPodDispatcher
        import requests

        env = {
            "RUNPOD_ENDPOINT_ID": "endpoint-1",
            "RUNPOD_API_KEY": "secret-key",
            "RUNPOD_DISPATCH_RETRIES": "1",
        }
        with patch(
            "backend.runpod.dispatcher.requests.post",
            side_effect=requests.Timeout("slow"),
        ) as post:
            result = RunPodDispatcher(env).submit("job-1", "model-lab")
        self.assertFalse(result.submitted)
        self.assertEqual(result.error_code, "request_failed")
        self.assertEqual(post.call_count, 2)


if __name__ == "__main__":
    unittest.main()
