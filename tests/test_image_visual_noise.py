import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import numpy as np

from backend.pipeline.orchestrator import run_pipeline


class FakeImageJob:
    def __init__(self, root, mode):
        self.job_id = f"{mode}-noise"
        self._root = Path(root)
        self.config = {
            "hide_mode": mode,
            "quality": "fast",
            "visual_noise_enabled": True,
            "visual_noise_type": "salt_pepper",
            "visual_noise_intensity": 0.7,
            "metadata_clean": False,
        }

    @property
    def output_image_path(self):
        return self._root / "output.png"


class ImageVisualNoiseTests(unittest.TestCase):
    def test_hide_image_modes_apply_visual_noise_after_the_primary_attack(self):
        original = np.full((8, 10, 3), 100, dtype=np.uint8)
        attacked = np.full((8, 10, 3), 101, dtype=np.uint8)
        noised = np.full((8, 10, 3), 202, dtype=np.uint8)

        for mode in ("hide_image_1", "hide_image_2"):
            with self.subTest(mode=mode), TemporaryDirectory() as root:
                attack = Mock()
                attack.perturb_frames.return_value = [attacked]
                with patch("backend.pipeline.orchestrator.cv2.imread", return_value=original), patch(
                    "backend.pipeline.orchestrator.cv2.imwrite", return_value=True
                ) as write_image, patch(
                    "backend.pipeline.orchestrator.create_attack", return_value=attack
                ), patch(
                    "backend.pipeline.orchestrator.visual_noise_from_config",
                    return_value=noised,
                ) as apply_noise, patch("backend.pipeline.orchestrator.job_manager"):
                    result = run_pipeline(FakeImageJob(root, mode), "/tmp/input.png")

                apply_noise.assert_called_once_with(attacked, unittest.mock.ANY)
                np.testing.assert_array_equal(write_image.call_args.args[1], noised)
                self.assertEqual(result["hide_mode"], mode)


if __name__ == "__main__":
    unittest.main()
