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
            "open-nsfw-definition",
            "open-nsfw-weights",
            "insightface-antelope-recognition",
            "insightface-antelope-detection",
        }
        self.assertEqual(ids, expected)

    def test_hv5_safety_artifacts_are_immutable_and_required(self):
        manifest = json.loads((ROOT / "packaging/model_manifest.json").read_text())
        entries = {
            entry["id"]: entry for entry in manifest["models"]
            if entry["id"].startswith("open-nsfw-")
        }

        self.assertEqual(set(entries), {"open-nsfw-definition", "open-nsfw-weights"})
        for entry in entries.values():
            self.assertTrue(entry["required"])
            self.assertIn("hide_video_5", entry["modules"])
            self.assertIn(
                "a4e13931465f4380742545932657eeea0a10aa48", entry["url"]
            )

    def test_manifest_never_stages_uploads_or_jobs(self):
        manifest = json.loads((ROOT / "packaging/model_manifest.json").read_text())
        destinations = [entry["destination"] for entry in manifest["models"]]
        self.assertFalse(any("upload" in path or "jobs" in path for path in destinations))

    def test_insightface_validator_artifacts_are_immutable_and_local_only(self):
        manifest = json.loads((ROOT / "packaging/model_manifest.json").read_text())
        entries = {
            entry["id"]: entry for entry in manifest["models"]
            if entry["id"].startswith("insightface-antelope-")
        }

        self.assertEqual(set(entries), {
            "insightface-antelope-recognition",
            "insightface-antelope-detection",
        })
        self.assertEqual(
            entries["insightface-antelope-recognition"]["destination"],
            "insightface/antelopev2/glintr100.onnx",
        )
        self.assertEqual(
            entries["insightface-antelope-detection"]["destination"],
            "insightface/antelopev2/scrfd_10g_bnkps.onnx",
        )
        for entry in entries.values():
            self.assertTrue(entry["required"])
            self.assertEqual(entry["modules"], ["hide_video_2", "hide_video_7"])
            self.assertNotIn("url", entry)


if __name__ == "__main__":
    unittest.main()
