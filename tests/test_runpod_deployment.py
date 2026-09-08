import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "deploy" / "runpod" / "deployments.py"


def manifest_values():
    tree = ast.parse(MANIFEST.read_text(encoding="utf-8"))
    values = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            values[node.targets[0].id] = ast.literal_eval(node.value)
    return values


class RunpodDeploymentTests(unittest.TestCase):
    def setUp(self):
        self.values = manifest_values()
        self.deployments = self.values["DEPLOYMENTS"]

    def test_six_unique_targets_have_expected_capacity(self):
        by_target = {item["target"]: item for item in self.deployments}
        self.assertEqual(set(by_target), {"cpu", "cuda", "whisper", "validate", "media-cpu", "media-cuda"})
        self.assertEqual({key: value["max_workers"] for key, value in by_target.items()}, {
            "cpu": 8, "cuda": 3, "whisper": 1, "validate": 8,
            "media-cpu": 8, "media-cuda": 1,
        })

    def test_gpu_fallbacks_and_cache_volumes_are_pinned(self):
        self.assertEqual(self.values["DATACENTER"], "US-GA-2")
        self.assertEqual(self.values["VOLUME_SIZE_GB"], 20)
        self.assertEqual(self.values["VOLUME_MOUNT_PATH"], "/runpod-volume")
        self.assertEqual(len(self.values["GPU_TYPES"]), 4)
        self.assertEqual(set(self.values["VOLUMES"]), {"cpu", "cuda", "whisper"})

    def test_images_and_handler_exist(self):
        for profile in ("cpu", "cuda", "whisper"):
            self.assertTrue((ROOT / "deploy" / "runpod" / f"Dockerfile.{profile}").is_file())
        self.assertTrue((ROOT / "engine" / "runpod_handler.py").is_file())

    def test_runtime_environment_contains_no_database_secret(self):
        names = set(self.values["RUNTIME_ENV"])
        self.assertNotIn("DATABASE_URL", names)
        self.assertEqual(len(names), 7)


if __name__ == "__main__":
    unittest.main()
