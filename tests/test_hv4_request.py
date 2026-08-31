import unittest

from pydantic import ValidationError

from backend.api.routes_process import ProcessRequest


class HV4RequestTests(unittest.TestCase):
    def test_visual_noise_fields_are_accepted_for_every_video_mode(self):
        for mode in ("hide_video_1", "hide_video_2", "hide_video_3", "hide_video_4"):
            with self.subTest(mode=mode):
                request = ProcessRequest(
                    video_id="v",
                    hide_mode=mode,
                    visual_noise_enabled=True,
                    visual_noise_type="salt_pepper",
                    visual_noise_intensity=0.65,
                    hv4_target_text="alvo" if mode == "hide_video_4" else "",
                )
                self.assertTrue(request.visual_noise_enabled)
                self.assertEqual(request.visual_noise_type, "salt_pepper")
                self.assertEqual(request.visual_noise_intensity, 0.65)

    def test_visual_noise_rejects_unknown_type_and_out_of_range_intensity(self):
        with self.assertRaises(ValueError):
            ProcessRequest(video_id="v", visual_noise_type="speckle")
        with self.assertRaises(ValueError):
            ProcessRequest(video_id="v", visual_noise_intensity=1.1)

    def test_existing_modes_do_not_require_hv4_target(self):
        for mode in ("hide_video_1", "hide_video_2", "hide_video_3"):
            with self.subTest(mode=mode):
                self.assertEqual(
                    ProcessRequest(video_id="v", hide_mode=mode).hide_mode,
                    mode,
                )

    def test_hv4_requires_nonempty_target(self):
        with self.assertRaises(ValidationError):
            ProcessRequest(
                video_id="v",
                hide_mode="hide_video_4",
                hv4_target_text="   ",
            )

    def test_hv4_accepts_bounded_settings(self):
        request = ProcessRequest(
            video_id="v",
            hide_mode="hide_video_4",
            hv4_target_text="receitas",
            hv4_language="pt",
            hv4_model="base",
            hv4_epsilon=0.01,
            hv4_steps=150,
            hv4_audio_enabled=True,
            hv4_audio_mode="noise,jitter",
            hv4_audio_intensity=0.4,
            hv4_audio_seed=7,
        )
        self.assertEqual(request.hv4_target_text, "receitas")
        self.assertTrue(request.hv4_audio_enabled)
        self.assertEqual(request.hv4_audio_mode, "noise,jitter")
        self.assertEqual(request.hv4_audio_intensity, 0.4)
        self.assertEqual(request.hv4_audio_seed, 7)

    def test_hv4_rejects_out_of_range_settings(self):
        with self.assertRaises(ValidationError):
            ProcessRequest(
                video_id="v",
                hide_mode="hide_video_4",
                hv4_target_text="receitas",
                hv4_epsilon=0.5,
                hv4_steps=2,
            )

    def test_metadata_location_default_is_deferred_to_the_selected_profile(self):
        request = ProcessRequest(video_id="v", metadata_mode="simulate_iphone")
        self.assertIsNone(request.metadata_include_location)


if __name__ == "__main__":
    unittest.main()
