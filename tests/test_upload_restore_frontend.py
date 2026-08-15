import unittest
from pathlib import Path


class UploadRestoreFrontendTests(unittest.TestCase):
    def test_upload_is_remembered_and_restored_after_refresh(self):
        source = Path("frontend/js/upload.js").read_text(encoding="utf-8")
        self.assertIn("sessionStorage.setItem", source)
        self.assertIn("sessionStorage.getItem", source)
        self.assertIn("/api/uploads/latest", source)
        self.assertIn("onUploadComplete(upload.upload_id", source)

    def test_restored_upload_can_be_permanently_removed(self):
        source = Path("frontend/js/upload.js").read_text(encoding="utf-8")
        markup = Path("frontend/index.html").read_text(encoding="utf-8")
        self.assertIn('id="btn-remove-upload"', markup)
        self.assertIn("async function removeCurrentUpload()", source)
        self.assertIn("fetch(`/api/uploads/${videoId}`, { method: 'DELETE' })", source)
        self.assertIn("sessionStorage.removeItem(LAST_UPLOAD_KEY)", source)


if __name__ == "__main__":
    unittest.main()
