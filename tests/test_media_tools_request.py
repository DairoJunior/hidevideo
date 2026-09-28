import unittest

from pydantic import ValidationError

from backend.api.routes_process import ProcessRequest, build_job_config


class MediaToolsRequestTests(unittest.TestCase):
    def test_standalone_mode_persists_only_metadata_and_visual_noise(self):
        request = ProcessRequest(
            video_id="upload-123",
            hide_mode="media_tools",
            execution_route="local",
            visual_noise_enabled=True,
            visual_noise_type="uniform",
            visual_noise_intensity=0.4,
            metadata_clean=True,
            metadata_mode="simulate_mobile",
            metadata_seed=91,
            metadata_include_location=False,
        )

        self.assertEqual(
            build_job_config(request),
            {
                "hide_mode": "media_tools",
                "execution_route": "local",
                "visual_noise_enabled": True,
                "visual_noise_type": "uniform",
                "visual_noise_intensity": 0.4,
                "metadata_clean": True,
                "metadata_mode": "simulate_mobile",
                "metadata_seed": 91,
                "metadata_include_location": False,
            },
        )

    def test_standalone_mode_rejects_attack_and_audio_fields(self):
        with self.assertRaises(ValidationError):
            ProcessRequest(
                video_id="upload-123",
                hide_mode="media_tools",
                target_model="both",
            )

    def test_standalone_mode_requires_at_least_one_selected_operation(self):
        with self.assertRaises(ValidationError):
            ProcessRequest(
                video_id="upload-123",
                hide_mode="media_tools",
                metadata_clean=False,
                visual_noise_enabled=False,
            )


if __name__ == "__main__":
    unittest.main()
