import unittest
from pathlib import Path


class BatchLimitFrontendTests(unittest.TestCase):
    def test_picker_accepts_twenty_files_with_bounded_upload_concurrency(self):
        source = Path("frontend/js/upload.js").read_text(encoding="utf-8")
        markup = Path("frontend/index.html").read_text(encoding="utf-8")

        self.assertIn("const MAX_BATCH_SIZE = 20;", source)
        self.assertIn("await runBounded(indexes, 2", source)
        self.assertIn("Suporta até 20 vídeos simultâneos", markup)
        self.assertIn("Até 20 vídeos", markup)
        self.assertIn("Máx: 300 MB cada", markup)
        self.assertIn("const MAX_VIDEO_DURATION_SECONDS = 10 * 60;", source)
        self.assertIn("validateFileBeforeUpload(entry.file)", source)
        self.assertIn("Máx: 10 minutos cada", markup)


if __name__ == "__main__":
    unittest.main()
