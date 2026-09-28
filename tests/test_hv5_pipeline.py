import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from backend.core.content_safety import ContentSafetyResult
from backend.core.job_manager import Job


class HV5PipelineTests(unittest.TestCase):
    def test_hv5_layers_have_independent_implementation_boundaries(self):
        from backend.audio.hv5_audio import build_hv5_audio_config
        from backend.core.hv5_visual_noise import apply_hv5_visual_noise

        frame = np.zeros((2, 2, 3), dtype=np.uint8)
        output = apply_hv5_visual_noise(frame, enabled=False)
        self.assertIsNot(output, frame)
        np.testing.assert_array_equal(output, frame)
        self.assertEqual(
            build_hv5_audio_config({
                "hv5_audio_perturb": True,
                "hv5_audio_mode": "jitter,psycho",
                "hv5_audio_intensity": 0.35,
            }),
            {
                "enabled": True,
                "mode": "jitter,psycho",
                "intensity": 0.35,
                "profile": "custom",
                "cpu_only": True,
                "seed": None,
            },
        )

    @patch("backend.pipeline.hv5_pipeline.has_audio_stream")
    @patch("backend.pipeline.hv5_pipeline.get_video_info")
    def test_output_validation_rejects_dropped_audio(self, video_info, has_audio):
        from backend.pipeline.hv5_pipeline import validate_hv5_output

        video_info.side_effect = [
            {"duration_sec": 2.0, "total_frames": 60},
            {"duration_sec": 2.0, "total_frames": 60},
        ]
        has_audio.side_effect = [True, False]

        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "output.mp4"
            output.write_bytes(b"video")
            with self.assertRaisesRegex(ValueError, "output_validation_failed"):
                validate_hv5_output("input.mp4", str(output))

    @patch(
        "backend.pipeline.orchestrator._run_hv5_pipeline",
        return_value={"output_video": "out.mp4"},
    )
    def test_orchestrator_dispatches_hv5_before_legacy_frame_extraction(self, run_hv5):
        from backend.pipeline.orchestrator import run_pipeline

        job = Job(job_id="j", video_id="v", config={"hide_mode": "hide_video_5"})
        result = run_pipeline(job, "input.mp4", manage_job_lifecycle=False)

        self.assertEqual(result["output_video"], "out.mp4")
        run_hv5.assert_called_once()

    @patch("backend.pipeline.hv5_pipeline.job_manager")
    @patch("backend.pipeline.hv5_pipeline.create_hv5_attack")
    @patch("backend.pipeline.hv5_pipeline.screen_video_content")
    @patch("backend.pipeline.hv5_pipeline.get_video_info")
    def test_blocked_content_never_creates_attack(
        self, video_info, screen, create_attack, manager
    ):
        from backend.pipeline.hv5_pipeline import run_hv5_pipeline

        video_info.return_value = {"fps": 30.0}
        screen.return_value = ContentSafetyResult(True, 0.91, 4)
        job = Job(job_id="j", video_id="v", config={"hide_mode": "hide_video_5"})

        result = run_hv5_pipeline(job, "input.mp4", lambda *_: None)

        self.assertEqual(result["content_screening"]["status"], "blocked")
        create_attack.assert_not_called()
        manager.mark_blocked.assert_called_once_with("j", "content_policy_blocked")

    @patch("backend.pipeline.hv5_pipeline.create_hv5_attack")
    @patch("backend.pipeline.hv5_pipeline.screen_video_content")
    @patch("backend.pipeline.hv5_pipeline.get_video_info")
    def test_distributed_block_returns_explicit_terminal_protocol(
        self, video_info, screen, create_attack
    ):
        from backend.pipeline.hv5_pipeline import run_hv5_pipeline

        video_info.return_value = {"fps": 30.0}
        screen.return_value = ContentSafetyResult(True, 0.91, 4)
        job = Job(job_id="j", video_id="v", config={"hide_mode": "hide_video_5"})

        result = run_hv5_pipeline(
            job, "input.mp4", lambda *_: None, manage_job_lifecycle=False
        )

        self.assertEqual(result["terminal_state"], "blocked")
        self.assertEqual(result["reason_code"], "content_policy_blocked")
        create_attack.assert_not_called()

    @patch("backend.pipeline.hv5_pipeline.job_manager")
    @patch("backend.pipeline.hv5_pipeline.validate_hv5_output")
    @patch("backend.pipeline.hv5_pipeline.get_video_info")
    @patch("backend.pipeline.hv5_pipeline.reconstruct_streaming")
    @patch("backend.pipeline.hv5_pipeline.create_hv5_attack")
    @patch("backend.pipeline.hv5_pipeline.screen_video_content")
    def test_safe_content_streams_one_frame_at_a_time(
        self,
        screen,
        create_attack,
        reconstruct,
        video_info,
        validate_output,
        manager,
    ):
        from backend.pipeline.hv5_pipeline import run_hv5_pipeline

        screen.return_value = ContentSafetyResult(False, 0.1, 3)
        video_info.return_value = {
            "fps": 30.0,
            "duration_sec": 2.0,
            "total_frames": 60,
            "width": 320,
            "height": 240,
        }
        attack = Mock()
        attack.perturb_frames.side_effect = lambda frames, intermediate_transform=None: [
            intermediate_transform(frame) if intermediate_transform else frame
            for frame in frames
        ]
        create_attack.return_value = attack
        validate_output.return_value = video_info.return_value
        applied = []

        def run_stream(**kwargs):
            frame = np.zeros((2, 2, 3), dtype=np.uint8)
            applied.append((kwargs["apply_fn"](frame), frame))

        reconstruct.side_effect = run_stream

        with tempfile.TemporaryDirectory() as tmp:
            job = Job(
                job_id="j",
                video_id="v",
                config={"hide_mode": "hide_video_5", "metadata_clean": False},
                workspace_root=Path(tmp),
            )
            result = run_hv5_pipeline(job, "input.mp4", lambda *_: None)

        np.testing.assert_array_equal(applied[0][0], applied[0][1])
        attack.perturb_frames.assert_called_once()
        attack.close.assert_called_once_with()
        self.assertTrue(result["streaming"])
        manager.mark_completed.assert_called_once()

    @patch("backend.pipeline.hv5_pipeline.job_manager")
    @patch("backend.pipeline.hv5_pipeline.validate_hv5_output")
    @patch("backend.pipeline.hv5_pipeline.get_video_info")
    @patch("backend.pipeline.hv5_pipeline.reconstruct_streaming")
    @patch("backend.pipeline.hv5_pipeline.hv5_visual_noise_from_config")
    @patch("backend.pipeline.hv5_pipeline.create_hv5_attack")
    @patch("backend.pipeline.hv5_pipeline.screen_video_content")
    def test_independent_visual_and_audio_layers_are_applied_in_hv5(
        self, screen, create_attack, visual_noise, reconstruct, video_info,
        validate_output, manager,
    ):
        from backend.pipeline.hv5_pipeline import run_hv5_pipeline

        screen.return_value = ContentSafetyResult(False, 0.1, 3)
        video_info.return_value = {
            "fps": 30.0, "duration_sec": 2.0, "total_frames": 60,
            "width": 320, "height": 240,
        }
        attack = Mock()
        attack.perturb_frames.side_effect = lambda frames, intermediate_transform=None: [
            intermediate_transform(frame) if intermediate_transform else frame
            for frame in frames
        ]
        create_attack.return_value = attack
        visual_noise.side_effect = lambda frame, config: frame
        validate_output.return_value = video_info.return_value

        def run_stream(**kwargs):
            kwargs["apply_fn"](np.zeros((2, 2, 3), dtype=np.uint8))

        reconstruct.side_effect = run_stream
        config = {
            "hide_mode": "hide_video_5", "metadata_clean": False,
            "hv5_visual_noise_enabled": True,
            "hv5_visual_noise_type": "uniform",
            "hv5_visual_noise_intensity": 0.4,
            "hv5_audio_perturb": True,
            "hv5_audio_mode": "jitter,psycho",
            "hv5_audio_intensity": 0.35,
        }
        with tempfile.TemporaryDirectory() as tmp:
            job = Job(
                job_id="j", video_id="v", config=config,
                workspace_root=Path(tmp),
            )
            run_hv5_pipeline(job, "input.mp4", lambda *_: None)

        visual_noise.assert_called_once()
        noise_config = visual_noise.call_args.args[1]
        self.assertEqual(noise_config["type"], "uniform")
        self.assertEqual(noise_config["intensity"], 0.4)
        self.assertEqual(reconstruct.call_args.kwargs["audio_perturb_config"], {
            "enabled": True,
            "mode": "jitter,psycho",
            "intensity": 0.35,
            "profile": "custom",
            "cpu_only": True,
            "seed": None,
        })


if __name__ == "__main__":
    unittest.main()
