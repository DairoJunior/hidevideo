import unittest

import numpy as np

from backend.core.visual_noise import apply_visual_noise


class VisualNoiseTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.full((80, 80, 3), 128, dtype=np.uint8)

    def test_disabled_noise_returns_unchanged_frame(self):
        result = apply_visual_noise(self.frame, enabled=False, noise_type="gaussian", intensity=0.5)
        np.testing.assert_array_equal(result, self.frame)

    def test_each_supported_noise_type_changes_pixels_and_preserves_frame_contract(self):
        for noise_type in ("gaussian", "uniform", "salt_pepper"):
            with self.subTest(noise_type=noise_type):
                result = apply_visual_noise(
                    self.frame,
                    enabled=True,
                    noise_type=noise_type,
                    intensity=0.5,
                    rng=np.random.default_rng(7),
                )
                self.assertEqual(result.shape, self.frame.shape)
                self.assertEqual(result.dtype, np.uint8)
                self.assertTrue(np.any(result != self.frame))

    def test_intensity_increases_gaussian_pixel_difference(self):
        low = apply_visual_noise(
            self.frame, True, "gaussian", 0.1, np.random.default_rng(11)
        )
        high = apply_visual_noise(
            self.frame, True, "gaussian", 0.9, np.random.default_rng(11)
        )
        low_delta = np.abs(low.astype(np.int16) - self.frame.astype(np.int16)).mean()
        high_delta = np.abs(high.astype(np.int16) - self.frame.astype(np.int16)).mean()
        self.assertGreater(high_delta, low_delta * 3)

    def test_unknown_noise_type_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unsupported visual noise type"):
            apply_visual_noise(self.frame, True, "unknown", 0.5)


if __name__ == "__main__":
    unittest.main()
