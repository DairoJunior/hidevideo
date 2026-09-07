import os
import unittest
from unittest import mock

from engine import runpod_handler


class RunpodHandlerTests(unittest.TestCase):
    def env(self, target):
        values = {name: "test" for name in runpod_handler.REQUIRED_ENV}
        values["HIDEVIDEO_WORKER_TARGET"] = target
        return mock.patch.dict(os.environ, values, clear=True)

    def test_rejects_non_object_input_without_starting_work(self):
        with self.env("cpu"), mock.patch.object(runpod_handler, "_prepare_for"):
            self.assertEqual(runpod_handler.handler({"input": "bad"}), {"ok": False, "error": "input must be an object"})

    def test_routes_pipeline_target(self):
        with self.env("cuda"), mock.patch.object(runpod_handler, "_prepare_for"), mock.patch.object(runpod_handler, "_pipeline", return_value={"done": True}) as call:
            result = runpod_handler.handler({"id": "request-1", "input": {"job_id": "job"}})
        self.assertTrue(result["ok"])
        call.assert_called_once_with({"job_id": "job"}, "runpod-cuda-request-1")

    def test_application_errors_are_returned(self):
        with self.env("validate"), mock.patch.object(runpod_handler, "_validation", side_effect=ValueError("bad upload")):
            result = runpod_handler.handler({"input": {}})
        self.assertFalse(result["ok"])
        self.assertIn("ValueError: bad upload", result["error"])

    def test_callback_delivery_error_is_re_raised_for_platform_retry(self):
        error = runpod_handler.CallbackDeliveryError("callback unavailable")
        with self.env("validate"), mock.patch.object(runpod_handler, "_validation", side_effect=error):
            with self.assertRaises(runpod_handler.CallbackDeliveryError):
                runpod_handler.handler({"input": {}})


if __name__ == "__main__":
    unittest.main()
