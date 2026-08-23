import json
import unittest
from pathlib import Path


class NextLocalComposeTests(unittest.TestCase):
    def test_next_overlay_keeps_legacy_and_adds_healthchecked_frontend(self):
        config = json.loads(Path("compose.next-local.yml").read_text(encoding="utf-8"))
        frontend = config["services"]["next-frontend"]
        self.assertEqual(frontend["ports"], ["127.0.0.1:3000:3000"])
        self.assertIn("healthcheck", frontend)
        self.assertEqual(frontend["environment"]["HIDEVIDEO_API_ORIGIN"], "http://local-web:8000")
        self.assertEqual(frontend["build"]["args"]["HIDEVIDEO_API_ORIGIN"], "http://local-web:8000")
        self.assertNotIn("local-web", config.get("services", {}))
        self.assertTrue(frontend["read_only"])
        self.assertEqual(frontend["user"], "1001:1001")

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
