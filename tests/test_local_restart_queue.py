import unittest
from unittest.mock import patch


class LocalRestartQueueTests(unittest.TestCase):
    def test_shutdown_cancels_queued_local_pipelines_without_waiting(self):
        from backend.api import routes_process

        class FakeExecutor:
            def __init__(self):
                self.calls = []

            def shutdown(self, **kwargs):
                self.calls.append(kwargs)

        executor = FakeExecutor()
        with patch.object(routes_process, "_pipeline_executor", executor):
            routes_process.shutdown_pipeline_executor()
            self.assertIsNone(routes_process._pipeline_executor)

        self.assertEqual(executor.calls, [{"wait": False, "cancel_futures": True}])

    def test_shutdown_signal_stops_progress_callback(self):
        from backend.api import routes_process

        routes_process._pipeline_shutdown_event.set()
        with self.assertRaises(routes_process.PipelineShutdown):
            routes_process._check_pipeline_shutdown()


if __name__ == "__main__":
    unittest.main()
