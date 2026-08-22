import unittest

from pydantic import ValidationError

from backend.api.routes_process import ProcessRequest
from backend.auth.models import ALL_MODULES


class HV5RequestTests(unittest.TestCase):
    def test_hv5_is_a_grantable_module(self):
        self.assertIn("hide_video_5", ALL_MODULES)

    def test_hv5_accepts_bounded_configuration(self):
        request = ProcessRequest(
            video_id="video-1",
            hide_mode="hide_video_5",
            lsb_mode="cloak",
            lsb_intensity=0.6,
            lsb_affect_bits=1,
            hv5_diversity_intensity=0.35,
            hv5_compression_robust=True,
            hv5_compression_quality_min=65,
            hv5_compression_quality_max=90,
            hv5_ensemble_enabled=True,
            hv5_ensemble_profile="balanced",
        )

        self.assertEqual(request.hide_mode, "hide_video_5")
        self.assertEqual(request.hv5_ensemble_profile, "balanced")

    def test_hv5_rejects_invalid_ranges_and_profiles(self):
        with self.assertRaises(ValidationError):
            ProcessRequest(
                video_id="v",
                hide_mode="hide_video_5",
                hv5_diversity_intensity=1.1,
            )

        with self.assertRaises(ValidationError):
            ProcessRequest(
                video_id="v",
                hide_mode="hide_video_5",
                hv5_ensemble_profile="arbitrary",
            )

    def test_hv5_rejects_reversed_compression_range(self):
        with self.assertRaises(ValidationError):
            ProcessRequest(
                video_id="v",
                hide_mode="hide_video_5",
                hv5_compression_quality_min=91,
                hv5_compression_quality_max=70,
            )


if __name__ == "__main__":
    unittest.main()
