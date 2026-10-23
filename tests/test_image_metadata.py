import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image, PngImagePlugin

from backend.pipeline.orchestrator import run_pipeline


class FakeImageJob:
    def __init__(self, root, mode, metadata_mode):
        self.job_id = f"{mode}-{metadata_mode}"
        self._root = Path(root)
        self.config = {
            "hide_mode": mode,
            "quality": "fast",
            "metadata_clean": True,
            "metadata_mode": metadata_mode,
        }

    @property
    def output_image_path(self):
        return self._root / "output.png"


def write_tagged_png(path):
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("GPS", "REAL-LOCATION")
    metadata.add_text("Software", "REAL-SOFTWARE")
    Image.new("RGB", (12, 8), (90, 100, 110)).save(path, pnginfo=metadata)


class ImageMetadataPipelineTests(unittest.TestCase):
    def run_image_pipeline(self, root, mode, metadata_mode):
        source = Path(root) / "source.png"
        write_tagged_png(source)
        attack = Mock()
        attack.perturb_frames.side_effect = lambda frames: [
            np.clip(np.asarray(frames[0], dtype=np.int16) + 1, 0, 255).astype(np.uint8)
        ]
        job = FakeImageJob(root, mode, metadata_mode)

        with patch(
            "backend.pipeline.orchestrator.create_attack", return_value=attack
        ), patch("backend.pipeline.orchestrator.job_manager"):
            result = run_pipeline(job, str(source))
        return job.output_image_path, result

    def test_strip_removes_original_metadata_in_both_image_modules(self):
        for mode in ("hide_image_1", "hide_image_2"):
            with self.subTest(mode=mode), TemporaryDirectory() as root:
                output, result = self.run_image_pipeline(root, mode, "strip")

                with Image.open(output) as image:
                    self.assertNotIn("GPS", image.info)
                    self.assertNotIn("Software", image.info)
                self.assertEqual(
                    result["metadata"],
                    {"enabled": True, "mode": "strip", "success": True},
                )

    def test_spoof_replaces_original_metadata_in_both_image_modules(self):
        for mode in ("hide_image_1", "hide_image_2"):
            with self.subTest(mode=mode), TemporaryDirectory() as root:
                output, result = self.run_image_pipeline(root, mode, "spoof")

                with Image.open(output) as image:
                    self.assertNotEqual(image.info.get("GPS"), "REAL-LOCATION")
                    self.assertNotEqual(image.info.get("Software"), "REAL-SOFTWARE")
                    self.assertIn("Make", image.info)
                    self.assertIn("Model", image.info)
                    self.assertIn("Location", image.info)
                    self.assertIn("Creation Time", image.info)
                self.assertEqual(
                    result["metadata"],
                    {"enabled": True, "mode": "spoof", "success": True},
                )

    def test_metadata_failure_is_partial_and_forwards_profile_options(self):
        with TemporaryDirectory() as root:
            source = Path(root) / "source.png"
            write_tagged_png(source)
            job = FakeImageJob(root, "hide_image_1", "simulate_mobile")
            job.config.update(metadata_seed=91, metadata_include_location=True)
            attack = Mock()
            attack.perturb_frames.side_effect = lambda frames: [
                np.clip(np.asarray(frames[0], dtype=np.int16) + 1, 0, 255).astype(np.uint8)
            ]
            observed = {}

            def metadata(_source, _destination, **kwargs):
                observed.update(kwargs)
                return False

            with patch(
                "backend.pipeline.orchestrator.create_attack", return_value=attack
            ), patch(
                "backend.pipeline.orchestrator.process_image_metadata", side_effect=metadata,
            ), patch("backend.pipeline.orchestrator.job_manager"):
                result = run_pipeline(job, str(source))

            self.assertEqual(observed["seed"], 91)
            self.assertTrue(observed["include_location"])
            self.assertTrue(job.output_image_path.is_file())
            self.assertEqual(result["delivery_status"], "partial_success")
            self.assertIn("metadata_not_applied", result["delivery_issues"])

    def test_unchanged_image_is_retained_but_never_reported_as_verified(self):
        with TemporaryDirectory() as root:
            source = Path(root) / "source.png"
            write_tagged_png(source)
            job = FakeImageJob(root, "hide_image_1", "strip")
            attack = Mock()
            attack.perturb_frames.side_effect = lambda frames: [
                np.array(frames[0], copy=True)
            ]

            with patch(
                "backend.pipeline.orchestrator.create_attack", return_value=attack,
            ), patch("backend.pipeline.orchestrator.job_manager"):
                result = run_pipeline(job, str(source))

            self.assertTrue(job.output_image_path.is_file())
            self.assertFalse(result["delivery_validation"]["effect_survived"])
            self.assertEqual(result["delivery_validation"]["effect_status"], "not_retained")
            self.assertEqual(result["delivery_status"], "partial_success")
            self.assertIn("base_effect_not_confirmed", result["delivery_issues"])


if __name__ == "__main__":
    unittest.main()
