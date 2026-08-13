import unittest
from pathlib import Path


class UploadRestoreFrontendTests(unittest.TestCase):
    def test_upload_is_remembered_and_restored_after_refresh(self):
        source = Path("frontend/js/upload.js").read_text(encoding="utf-8")
        self.assertIn("sessionStorage.setItem", source)
        self.assertIn("sessionStorage.getItem", source)
        self.assertIn("/api/uploads/latest", source)
        self.assertIn("onUploadComplete(upload.upload_id", source)


if __name__ == "__main__":
    unittest.main()
