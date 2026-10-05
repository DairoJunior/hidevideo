import os
import unittest
from unittest.mock import patch


class RunPodHandlerTests(unittest.TestCase):
    def test_valid_input_runs_one_targeted_job(self):
        from backend.runpod import handler

        runner = unittest.mock.Mock()
        runner.run_job.return_value = True
        with patch.object(handler, "_build_runner", return_value=runner):
            with patch.dict(os.environ, {
                "DATABASE_URL": "postgresql://db/app",
                "R2_ENDPOINT_URL": "https://bucket.r2.cloudflarestorage.com",
                "R2_BUCKET": "hidevideo-media",
                "R2_ACCESS_KEY_ID": "access",
                "R2_SECRET_ACCESS_KEY": "secret",
            }, clear=False):
                result = handler.handle({"input": {
                    "job_id": "00000000-0000-0000-0000-000000000020",
                    "worker_class": "model-lab",
                }})

        self.assertEqual(result, {
            "status": "completed",
            "job_id": "00000000-0000-0000-0000-000000000020",
        })
        runner.run_job.assert_called_once_with(
            "00000000-0000-0000-0000-000000000020"
        )

    def test_missing_input_is_rejected_without_building_worker(self):
        from backend.runpod import handler

        with patch.object(handler, "_build_runner") as build:
            result = handler.handle({})

        self.assertEqual(result, {"status": "error", "error": "invalid_input"})
        build.assert_not_called()

    def test_invalid_job_id_is_rejected(self):
        from backend.runpod import handler

        result = handler.handle({"input": {"job_id": "not-a-uuid"}})

        self.assertEqual(result, {"status": "error", "error": "invalid_job_id"})

    def test_unsupported_worker_class_is_rejected(self):
        from backend.runpod import handler

        result = handler.handle({"input": {
            "job_id": "00000000-0000-0000-0000-000000000020",
            "worker_class": "unknown",
        }})

        self.assertEqual(result, {
            "status": "error",
            "error": "unsupported_worker_class",
        })


if __name__ == "__main__":
    unittest.main()
