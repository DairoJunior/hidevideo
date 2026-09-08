import json
import unittest
from pathlib import Path


class LocalComposeTests(unittest.TestCase):
    def test_backend_accepts_only_expected_internal_proxy_aliases(self):
        base = json.loads(Path("compose.local.yml").read_text(encoding="utf-8"))
        allowed = base["services"]["local-web"]["environment"]["ADVERSARIAL_VIDEO_ALLOWED_HOSTS"].split(",")
        self.assertIn("local-web", allowed)
        self.assertNotIn("*", allowed)

    def test_backend_uses_current_versioned_source_without_hiding_data_volumes(self):
        base = json.loads(Path("compose.local.yml").read_text(encoding="utf-8"))
        volumes = base["services"]["local-web"]["volumes"]
        self.assertIn("./backend:/app/backend:ro", volumes)
        self.assertIn("./frontend:/app/frontend:ro", volumes)
        self.assertIn("./packaging:/app/packaging:ro", volumes)
        self.assertIn("./alembic.ini:/app/alembic.ini:ro", volumes)
        self.assertIn("hidevideo_local_uploads:/app/backend/uploads", volumes)
        self.assertIn("hidevideo_local_jobs:/app/backend/jobs", volumes)


if __name__ == "__main__":
    unittest.main()
