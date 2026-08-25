import unittest

from pydantic import ValidationError

from backend.api.routes_process import ProcessRequest, build_job_config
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
            hv5_visual_noise_enabled=True,
            hv5_visual_noise_type="salt_pepper",
            hv5_visual_noise_intensity=0.45,
            hv5_audio_perturb=True,
            hv5_audio_mode="jitter,psycho",
            hv5_audio_intensity=0.35,
        )

        self.assertEqual(request.hide_mode, "hide_video_5")
        self.assertEqual(request.hv5_ensemble_profile, "balanced")
        self.assertTrue(request.hv5_visual_noise_enabled)
        self.assertEqual(request.hv5_audio_mode, "jitter,psycho")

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

    def test_hv5_rejects_invalid_independent_noise_controls(self):
        for field, value in (
            ("hv5_visual_noise_type", "shared-or-unknown"),
            ("hv5_visual_noise_intensity", 1.1),
            ("hv5_audio_mode", "shell"),
            ("hv5_audio_intensity", 0.0),
        ):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                ProcessRequest.model_validate({
                    "video_id": "v",
                    "hide_mode": "hide_video_5",
                    field: value,
                })

    def test_hv5_rejects_unknown_client_fields(self):
        with self.assertRaises(ValidationError):
            ProcessRequest.model_validate(
                {
                    "video_id": "v",
                    "hide_mode": "hide_video_5",
                    "model_path": "/tmp/untrusted.pt",
                    "arbitrary_model": "attacker-controlled",
                }
            )

    def test_hv5_rejects_legacy_attack_controls(self):
        for field, value in (
            ("clip_target_text", "x" * 1_000_000),
            ("ensemble_models", ["x"] * 100_000),
            ("eps", 0.1),
            ("lambda_yolo", 1.0),
            ("lambda_clip", 1.0),
        ):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                ProcessRequest.model_validate({
                    "video_id": "v",
                    "hide_mode": "hide_video_5",
                    field: value,
                })

    def test_hv5_persists_only_its_narrow_job_contract(self):
        config = build_job_config(ProcessRequest(
            video_id="v",
            hide_mode="hide_video_5",
            metadata_clean=False,
        ))

        self.assertEqual(config["hide_mode"], "hide_video_5")
        self.assertFalse(config["metadata_clean"])
        self.assertIn("hv5_visual_noise_enabled", config)
        self.assertIn("hv5_audio_perturb", config)
        self.assertNotIn("clip_target_text", config)
        self.assertNotIn("ensemble_models", config)
        self.assertNotIn("eps", config)


if __name__ == "__main__":
    unittest.main()
