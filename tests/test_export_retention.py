import inspect
import unittest


class ExportRetentionTests(unittest.TestCase):
    def test_download_does_not_schedule_immediate_cleanup(self):
        from backend.api import routes_export

        source = inspect.getsource(routes_export.export_video)
        self.assertNotIn("BackgroundTask", source)
        self.assertNotIn("_cleanup_after_download", source)


if __name__ == "__main__":
    unittest.main()
