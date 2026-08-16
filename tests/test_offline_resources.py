import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class OfflineResourceTests(unittest.TestCase):
    def test_model_paths_resolve_inside_configured_offline_root(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            models = Path(temp_dir) / "models"
            (models / "whisper").mkdir(parents=True)
            (models / "clip").mkdir()
            (models / "yolo").mkdir()
            (models / "yolo" / "yolov8n.pt").touch()

            from backend.core.model_paths import (
                clip_download_root,
                resolve_yolo_weight,
                whisper_download_root,
            )

            with patch.dict(
                os.environ, {"ADVERSARIAL_VIDEO_MODEL_DIR": str(models)}, clear=False
            ):
                resolved_models = models.resolve()
                self.assertEqual(whisper_download_root(), resolved_models / "whisper")
                self.assertEqual(clip_download_root(), resolved_models / "clip")
                self.assertEqual(
                    resolve_yolo_weight("yolov8n.pt"),
                    resolved_models / "yolo" / "yolov8n.pt",
                )

    def test_missing_yolo_weight_stays_inside_configured_writable_cache(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            from backend.core.model_paths import resolve_yolo_weight

            with patch.dict(
                os.environ,
                {"ADVERSARIAL_VIDEO_MODEL_DIR": str(Path(temp_dir) / "models")},
                clear=False,
            ):
                self.assertEqual(
                    resolve_yolo_weight("unknown.pt"),
                    (Path(temp_dir) / "models" / "yolo" / "unknown.pt").resolve(),
                )

    def test_bundled_ffmpeg_prefers_declared_executable(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            executable = Path(temp_dir) / "ffmpeg"
            executable.touch()

            from backend.core.ffmpeg_path import bundled_ffmpeg

            with patch.dict(
                os.environ, {"ADVERSARIAL_VIDEO_FFMPEG": str(executable)}, clear=False
            ):
                self.assertEqual(bundled_ffmpeg(), str(executable))


if __name__ == "__main__":
    unittest.main()
