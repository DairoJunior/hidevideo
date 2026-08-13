import unittest
from pathlib import Path


class ResumableUploadApiContractTests(unittest.TestCase):
    def test_authenticated_chunk_lifecycle_routes_exist(self):
        source = Path("backend/api/routes_upload.py").read_text(encoding="utf-8")
        for route in (
            '"/api/uploads/start"',
            '"/api/uploads/{upload_id}/chunk"',
            '"/api/uploads/{upload_id}"',
            '"/api/uploads/{upload_id}/complete"',
        ):
            self.assertIn(route, source)
        self.assertIn("Depends(get_current_user)", source)
        self.assertIn("committed_offset", source)


if __name__ == "__main__":
    unittest.main()
