import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class ModelBootstrapTests(unittest.TestCase):
    def test_missing_yolo_weight_resolves_inside_configured_writable_cache(self):
        from backend.core.model_paths import configure_model_environment, resolve_yolo_weight

        with tempfile.TemporaryDirectory() as temp_dir, patch.dict(
            os.environ, {"ADVERSARIAL_VIDEO_MODEL_DIR": temp_dir}, clear=False
        ):
            configure_model_environment()
            expected = Path(temp_dir).resolve() / "yolo" / "yolov8n.pt"
            self.assertEqual(resolve_yolo_weight("yolov8n.pt"), expected)
            self.assertTrue(expected.parent.is_dir())

    def test_downloads_missing_model_and_verifies_checksum(self):
        from desktop.bootstrap import prepare_models

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "source.pt"
            source.write_bytes(b"verified-model")
            manifest = root / "manifest.json"
            manifest.write_text(
                json.dumps(
                    {
                        "models": [
                            {
                                "id": "test-model",
                                "destination": "models/test.pt",
                                "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                                "url": source.as_uri(),
                            }
                        ]
                    }
                )
            )

            model_root = root / "installed-models"
            prepare_models(manifest, model_root)

            self.assertEqual((model_root / "test.pt").read_bytes(), b"verified-model")

    def test_rejects_download_with_wrong_checksum(self):
        from desktop.bootstrap import prepare_models

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "source.pt"
            source.write_bytes(b"tampered")
            manifest = root / "manifest.json"
            manifest.write_text(
                json.dumps(
                    {
                        "models": [
                            {
                                "id": "test-model",
                                "destination": "models/test.pt",
                                "sha256": "0" * 64,
                                "url": source.as_uri(),
                            }
                        ]
                    }
                )
            )

            with self.assertRaisesRegex(ValueError, "Checksum inválido"):
                prepare_models(manifest, root / "installed-models")


if __name__ == "__main__":
    unittest.main()
