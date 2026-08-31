import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.pipeline.orchestrator import run_pipeline


class FakeJob:
    def __init__(self, root):
        self.job_id = "hv4-test"
        self.output_video_path = Path(root) / "out.mp4"
        self.config = {
            "hide_mode": "hide_video_4",
            "hv4_target_text": "receitas",
            "hv4_language": "pt",
            "hv4_model": "tiny",
            "hv4_epsilon": 0.01,
            "hv4_steps": 20,
            "metadata_clean": False,
        }


class HV4DispatchTests(unittest.TestCase):
    def test_hv4_bypasses_frame_pipeline(self):
        attack_result = {
            "target_text": "receitas",
            "adversarial_transcript": "receitas",
            "target_matched": True,
        }
        with TemporaryDirectory() as root, patch(
            "backend.audio.asr_attack.attack_video_audio",
            return_value=attack_result,
        ), patch(
            "backend.pipeline.orchestrator.extract_frames",
            side_effect=AssertionError("frame path used"),
        ), patch(
            "backend.pipeline.orchestrator.get_video_info",
            return_value={"total_frames": 12},
        ), patch(
            "backend.pipeline.orchestrator.job_manager",
        ):
            result = run_pipeline(FakeJob(root), str(Path(root) / "input.mp4"))

        self.assertEqual(result["hide_mode"], "hide_video_4")
        self.assertTrue(result["hv4"]["target_matched"])
        self.assertEqual(result["video_info"]["total_frames"], 12)

    def test_hv4_applies_visual_noise_to_the_audio_attack_output(self):
        job = FakeJob("/tmp")
        job.config.update({
            "visual_noise_enabled": True,
            "visual_noise_type": "uniform",
            "visual_noise_intensity": 0.4,
        })
        attack_result = {"target_text": "receitas", "target_matched": True}
        with patch(
            "backend.audio.asr_attack.attack_video_audio", return_value=attack_result
        ), patch(
            "backend.pipeline.orchestrator.apply_visual_noise_to_video"
        ) as apply_noise, patch(
            "backend.pipeline.orchestrator.get_video_info", return_value={"total_frames": 12}
        ), patch("backend.pipeline.orchestrator.job_manager"):
            run_pipeline(job, "/tmp/input.mp4")

        apply_noise.assert_called_once_with(
            str(job.output_video_path),
            job.config,
            progress_callback=unittest.mock.ANY,
        )

    def test_hv4_passes_its_owned_audio_contract_to_the_attack(self):
        job = FakeJob("/tmp")
        job.config.update({
            "hv4_audio_enabled": True,
            "hv4_audio_mode": "combined,psycho",
            "hv4_audio_intensity": 0.45,
            "hv4_audio_seed": 13,
        })
        with patch(
            "backend.audio.asr_attack.attack_video_audio",
            return_value={"target_text": "receitas", "target_matched": False},
        ) as attack, patch(
            "backend.pipeline.orchestrator.get_video_info",
            return_value={"total_frames": 12},
        ), patch("backend.pipeline.orchestrator.job_manager"):
            run_pipeline(job, "/tmp/input.mp4")

        self.assertTrue(attack.call_args.kwargs["audio_perturb"])
        self.assertEqual(attack.call_args.kwargs["audio_mode"], "noise,jitter,psycho")
        self.assertEqual(attack.call_args.kwargs["audio_intensity"], 0.45)
        self.assertEqual(attack.call_args.kwargs["audio_seed"], 13)


if __name__ == "__main__":
    unittest.main()
