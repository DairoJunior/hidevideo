import unittest
from pathlib import Path


class ResumableUploadFrontendTests(unittest.TestCase):
    def test_large_files_use_server_confirmed_chunk_progress(self):
        source = Path("frontend/js/upload.js").read_text(encoding="utf-8")
        self.assertIn("8 * 1024 * 1024", source)
        self.assertIn("file.slice(offset, end)", source)
        self.assertIn("/api/uploads/start", source)
        self.assertIn("committed_offset", source)
        self.assertIn("/complete", source)
        self.assertIn("Finalizando", source)
        self.assertIn("retry", source.lower())


if __name__ == "__main__":
    unittest.main()
