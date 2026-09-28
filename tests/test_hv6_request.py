import unittest

from pydantic import ValidationError

from backend.api.routes_process import ProcessRequest, build_job_config
from backend.auth.models import ALL_MODULES


class HV6RequestTests(unittest.TestCase):
    def test_hv6_is_grantable_and_defaults_to_hybrid_balanced(self):
        self.assertIn("hide_video_6", ALL_MODULES)
        request = ProcessRequest(video_id="video-1", hide_mode="hide_video_6")
        self.assertEqual(request.hv6_strategy, "hybrid")
        self.assertEqual(request.hv6_strength, "balanced")
        self.assertEqual(request.hv6_face_policy, "continuous")
        self.assertTrue(request.hv6_face_enabled)
        self.assertTrue(request.hv6_ocr_enabled)
        self.assertTrue(request.hv6_content_enabled)
        self.assertTrue(request.hv6_hash_enabled)
        self.assertTrue(request.hv6_metadata_enabled)

    def test_hv6_accepts_the_closed_public_contract(self):
        request = ProcessRequest.model_validate({
            "video_id": "video-1",
            "hide_mode": "hide_video_6",
            "execution_route": "local",
            "hv6_strategy": "face_track",
            "hv6_strength": "intense",
            "hv6_face_policy": "strict",
            "hv6_face_enabled": True,
            "hv6_ocr_enabled": False,
            "hv6_content_enabled": True,
            "hv6_hash_enabled": True,
            "hv6_visual_enabled": True,
            "hv6_visual_type": "uniform",
            "hv6_visual_intensity": 0.4,
            "hv6_audio_enabled": True,
            "hv6_audio_profile": "complete",
            "hv6_audio_mode": "combined",
            "hv6_audio_intensity": 0.35,
            "hv6_audio_seed": 17,
            "hv6_metadata_enabled": True,
            "hv6_metadata_mode": "spoof",
        })
        self.assertEqual(request.hv6_strategy, "face_track")
        self.assertEqual(request.hv6_strength, "intense")
        self.assertEqual(request.hv6_face_policy, "strict")
        self.assertEqual(request.hv6_audio_profile, "complete")
        self.assertEqual(request.hv6_audio_seed, 17)

    def test_hv6_rejects_invalid_values_unknown_fields_and_empty_targets(self):
        invalid_payloads = [
            {"hv6_strategy": "unknown"},
            {"hv6_strength": "maximum"},
            {"hv6_face_policy": "unknown"},
            {"hv6_visual_type": "unknown"},
            {"hv6_visual_intensity": 1.1},
            {"hv6_audio_mode": "shell"},
            {"hv6_audio_intensity": 0.0},
            {"hv6_metadata_mode": "keep"},
            {"model_path": "/tmp/untrusted.pt"},
            {
                "hv6_face_enabled": False,
                "hv6_ocr_enabled": False,
                "hv6_content_enabled": False,
                "hv6_hash_enabled": False,
            },
        ]
        for extra in invalid_payloads:
            with self.subTest(extra=extra), self.assertRaises(ValidationError):
                ProcessRequest.model_validate({
                    "video_id": "v",
                    "hide_mode": "hide_video_6",
                    **extra,
                })

    def test_hv6_persists_only_its_contract(self):
        config = build_job_config(ProcessRequest(
            video_id="v", hide_mode="hide_video_6", hv6_strategy="full_frame"
        ))
        self.assertEqual(config["hide_mode"], "hide_video_6")
        self.assertEqual(config["hv6_strategy"], "full_frame")
        self.assertIn("hv6_visual_enabled", config)
        self.assertEqual(config["hv6_face_policy"], "continuous")
        self.assertNotIn("clip_target_text", config)
        self.assertNotIn("hv5_ensemble_enabled", config)


if __name__ == "__main__":
    unittest.main()
