import unittest
from pathlib import Path


class UploadRestoreFrontendTests(unittest.TestCase):
    def test_only_the_upload_remembered_in_this_session_is_restored(self):
        source = Path("frontend/js/upload.js").read_text(encoding="utf-8")
        self.assertIn("sessionStorage.setItem", source)
        self.assertIn("sessionStorage.getItem", source)
        self.assertIn("if (!remembered) return;", source)
        self.assertNotIn("/api/uploads/latest", source)
        self.assertIn("onUploadComplete(upload.upload_id", source)

    def test_logout_forgets_the_current_upload(self):
        markup = Path("frontend/index.html").read_text(encoding="utf-8")
        self.assertIn("sessionStorage.removeItem('hidevideo.lastUploadId')", markup)

    def test_restored_upload_can_be_permanently_removed(self):
        source = Path("frontend/js/upload.js").read_text(encoding="utf-8")
        markup = Path("frontend/index.html").read_text(encoding="utf-8")
        self.assertIn('id="btn-remove-upload"', markup)
        self.assertIn("async function removeCurrentUpload()", source)
        self.assertIn("fetch(`/api/uploads/${videoId}`, { method: 'DELETE' })", source)
        self.assertIn("sessionStorage.removeItem(LAST_UPLOAD_KEY)", source)


if __name__ == "__main__":
    unittest.main()
