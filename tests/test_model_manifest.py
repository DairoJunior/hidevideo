import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


class ModelManifestTests(unittest.TestCase):
    def test_manifest_covers_every_model_offered_by_the_application(self):
        manifest = json.loads((ROOT / "packaging/model_manifest.json").read_text())
        ids = {entry["id"] for entry in manifest["models"]}
        expected = {
            "whisper-tiny",
            "whisper-base",
            "whisper-small",
            "clip-vit-b-32",
            "clip-rn50",
            "yolo-v8n",
            "yolo-v8s",
            "yolo-v8m",
            "torchvision-resnet50",
            "torchvision-efficientnet-b0",
            "torchvision-vit-b-16",
            "torchvision-densenet121",
            "torchvision-mobilenet-v2",
            "torchvision-resnet18",
        }
        self.assertEqual(ids, expected)

    def test_manifest_never_stages_uploads_or_jobs(self):
        manifest = json.loads((ROOT / "packaging/model_manifest.json").read_text())
        destinations = [entry["destination"] for entry in manifest["models"]]
        self.assertFalse(any("upload" in path or "jobs" in path for path in destinations))


if __name__ == "__main__":
    unittest.main()
