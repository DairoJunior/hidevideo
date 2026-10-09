import unittest
from unittest.mock import Mock, patch


class RunPodProcessIntegrationTests(unittest.TestCase):
    def test_cloud_dispatch_uses_gpu_video_for_hv2(self):
        from backend.api.routes_process import dispatch_cloud_job

        dispatcher = Mock()
        dispatcher.submit.return_value = Mock(submitted=True, request_id="req-1")
        with patch("backend.api.routes_process.RunPodDispatcher", return_value=dispatcher):
            result = dispatch_cloud_job("job-1", "hide_video_2")
        self.assertEqual(result.request_id, "req-1")
        dispatcher.submit.assert_called_once_with(
            "job-1", "gpu-video", file_size_bytes=None
        )

    def test_cloud_dispatch_raises_retryable_error_when_submission_fails(self):
        from backend.api.routes_process import dispatch_cloud_job

        dispatcher = Mock()
        dispatcher.submit.return_value = Mock(submitted=False, error_code="request_failed")
        with patch("backend.api.routes_process.RunPodDispatcher", return_value=dispatcher):
            with self.assertRaisesRegex(RuntimeError, "runpod_dispatch_request_failed"):
                dispatch_cloud_job("job-1", "hide_video_7")


if __name__ == "__main__":
    unittest.main()
