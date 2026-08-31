import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from backend.core.job_manager import Job
from backend.pipeline.hv6_pipeline import run_hv6_pipeline, validate_hv6_output


class HV6PipelineTests(unittest.TestCase):
    def test_validation_requires_audio_parity_and_positive_duration(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "out.mp4"
            output.write_bytes(b"video")
            with patch("backend.pipeline.hv6_pipeline.get_video_info") as info, patch(
                "backend.pipeline.hv6_pipeline.has_audio_stream", side_effect=[True, False]
            ):
                info.side_effect = [
                    {"duration_sec": 10, "total_frames": 300},
                    {"duration_sec": 10, "total_frames": 300},
                ]
                with self.assertRaisesRegex(ValueError, "output_validation_failed"):
                    validate_hv6_output("input.mp4", str(output))

    def test_pipeline_streams_and_reports_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output.mp4"
            job = Job(job_id="j", video_id="v", workspace_root=Path(directory), config={
                "hide_mode": "hide_video_6",
                "hv6_strategy": "face_track",
                "hv6_metadata_enabled": False,
            })
            output = job.output_video_path
            attack = Mock()
            attack.fallback_used = True
            attack.diagnostics.return_value = {
                "policy": "continuous",
                "detector_failures": 1,
                "frames_without_face_region": 1,
                "tracked_region_reuses": 0,
                "last_detector_error": "detector offline",
            }
            attack.perturb_frame.side_effect = lambda frame: frame
            with patch("backend.pipeline.hv6_pipeline.create_hv6_attack", return_value=attack), patch(
                "backend.pipeline.hv6_pipeline.get_video_info",
                return_value={"fps": 30, "duration_sec": 1, "total_frames": 30},
            ), patch(
                "backend.pipeline.hv6_pipeline.reconstruct_streaming"
            ) as reconstruct, patch(
                "backend.pipeline.hv6_pipeline.validate_hv6_output",
                return_value={"fps": 30, "duration_sec": 1, "total_frames": 30},
            ):
                reconstruct.side_effect = lambda **kwargs: output.write_bytes(b"video")
                result = run_hv6_pipeline(job, "input.mp4", lambda *_: None, False)
            self.assertTrue(reconstruct.called)
            self.assertTrue(result["hv6"]["fallback_global_light"])
            self.assertEqual(result["hv6"]["face_detection"]["detector_failures"], 1)
            self.assertEqual(result["hv6"]["face_detection"]["policy"], "continuous")
            self.assertEqual(result["hide_mode"], "hide_video_6")
            attack.close.assert_called_once()

    def test_pipeline_fails_closed_when_requested_metadata_protection_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            job = Job(job_id="j", video_id="v", workspace_root=Path(directory), config={
                "hide_mode": "hide_video_6", "hv6_metadata_enabled": True,
            })
            attack = Mock(fallback_used=False)
            attack.perturb_frame.side_effect = lambda frame: frame
            with patch("backend.pipeline.hv6_pipeline.create_hv6_attack", return_value=attack), patch(
                "backend.pipeline.hv6_pipeline.get_video_info",
                return_value={"fps": 30, "duration_sec": 1, "total_frames": 30},
            ), patch("backend.pipeline.hv6_pipeline.reconstruct_streaming") as reconstruct, patch(
                "backend.pipeline.hv6_pipeline.process_metadata", return_value=False,
            ):
                reconstruct.side_effect = lambda **kwargs: job.output_video_path.write_bytes(b"video")
                with self.assertRaisesRegex(ValueError, "metadata_processing_failed"):
                    run_hv6_pipeline(job, "input.mp4", lambda *_: None, False)


if __name__ == "__main__":
    unittest.main()
