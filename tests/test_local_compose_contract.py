import json
import unittest
from pathlib import Path

from backend.workers.runner import resolve_worker_capabilities


class LocalComposeContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.compose = json.loads(Path("compose.local.yml").read_text(encoding="utf-8"))

    def test_only_web_is_published_and_only_on_loopback(self):
        services = self.compose["services"]
        self.assertEqual(services["local-web"]["ports"], ["127.0.0.1:8000:8000"])
        self.assertNotIn("ports", services["local-db"])
        self.assertNotIn("ports", services["local-object-store"])

    def test_web_is_forced_to_local_dependencies_and_capabilities(self):
        environment = self.compose["services"]["local-web"]["environment"]
        self.assertEqual(environment["HIDEVIDEO_ENVIRONMENT"], "local")
        self.assertIn("@local-db:5432/", environment["DATABASE_URL"])
        self.assertEqual(environment["R2_ENDPOINT_URL"], "http://local-object-store:9000")
        self.assertEqual(environment["R2_BUCKET"], "hidevideo-local")
        self.assertEqual(environment["HIDEVIDEO_DISTRIBUTED_WORKERS"], "0")
        self.assertEqual(environment["HIDEVIDEO_DIRECT_R2_UPLOAD"], "0")
        self.assertEqual(environment["HIDEVIDEO_DESKTOP_PAIRING"], "0")

    def test_web_waits_for_healthy_database_and_initialized_bucket(self):
        dependencies = self.compose["services"]["local-web"]["depends_on"]
        self.assertEqual(dependencies["local-db"]["condition"], "service_healthy")
        self.assertEqual(
            dependencies["local-object-init"]["condition"],
            "service_completed_successfully",
        )

    def test_local_storage_accepts_two_full_batches_before_retention_cleanup(self):
        environment = self.compose["services"]["local-web"]["environment"]
        storage_mb = int(environment["ADVERSARIAL_VIDEO_MAX_STORAGE_MB"])

        self.assertGreaterEqual(storage_mb, 2 * 20 * 300)

    def test_every_persistent_volume_is_explicitly_local(self):
        volumes = set(self.compose["volumes"])
        self.assertTrue(volumes)
        self.assertTrue(all(name.startswith("hidevideo_local_") for name in volumes))

    def test_local_runtime_data_is_excluded_from_docker_build_context(self):
        dockerignore = Path(".dockerignore").read_text(encoding="utf-8").splitlines()
        self.assertIn(".local-data/", dockerignore)

    def test_hv7_is_owned_by_cpu_video_not_cpu_audio(self):
        self.assertIn(
            "hide_video_7",
            resolve_worker_capabilities("cpu-video").allowed_modules,
        )
        self.assertNotIn(
            "hide_video_7",
            resolve_worker_capabilities("cpu-audio").allowed_modules,
        )


if __name__ == "__main__":
    unittest.main()
