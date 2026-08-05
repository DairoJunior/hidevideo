import unittest

from pydantic import ValidationError

from backend.api.routes_process import ProcessRequest


class HV4RequestTests(unittest.TestCase):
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
            hv4_model="tiny",
            hv4_epsilon=0.01,
            hv4_steps=150,
        )
        self.assertEqual(request.hv4_target_text, "receitas")

    def test_hv4_rejects_out_of_range_settings(self):
        with self.assertRaises(ValidationError):
            ProcessRequest(
                video_id="v",
                hide_mode="hide_video_4",
                hv4_target_text="receitas",
                hv4_epsilon=0.5,
                hv4_steps=2,
            )


if __name__ == "__main__":
    unittest.main()
