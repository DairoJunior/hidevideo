import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

from backend.pipeline.orchestrator import run_pipeline


class FakeJob:
    def __init__(self, root):
        self.job_id = "hv2-streaming-test"
        self.output_video_path = Path(root) / "out.mp4"
        self.config = {
            "hide_mode": "hide_video_2",
            "quality": "vps_cpu",
            "ocr_attack": False,
            "face_attack": False,
            "visual_noise_enabled": True,
            "metadata_clean": False,
        }


class FakeAttack:
    def perturb_frames(self, frames):
        return frames


class HV2StreamingPipelineTests(unittest.TestCase):
    def test_plain_hv2_streams_frames_instead_of_materializing_the_video(self):
        frame = np.zeros((8, 8, 3), dtype=np.uint8)

        def fake_stream(**kwargs):
            kwargs["apply_fn"](frame)
            return kwargs["output_path"], [frame], [0]

        with TemporaryDirectory() as root, patch(
            "backend.pipeline.orchestrator.get_video_info",
            return_value={
                "fps": 30.0,
                "width": 1080,
                "height": 1920,
                "total_frames": 2934,
                "duration_sec": 97.8,
            },
        ), patch(
            "backend.pipeline.orchestrator.extract_frames",
            return_value=iter((idx, frame) for idx in range(2934)),
        ), patch(
            "backend.pipeline.orchestrator.classify_frames",
            side_effect=AssertionError("plain HV2 must not load YOLO or CLIP"),
        ), patch(
            "backend.pipeline.orchestrator.create_attack",
            return_value=FakeAttack(),
        ), patch(
            "backend.pipeline.orchestrator.reconstruct_hv2_streaming",
            side_effect=fake_stream,
        ) as streaming, patch(
            "backend.pipeline.orchestrator.reconstruct_from_frames",
            side_effect=AssertionError("HV2 materialized every decoded frame"),
        ), patch(
            "backend.pipeline.orchestrator.visual_noise_from_config",
            side_effect=lambda value, _config: value,
        ) as visual_noise, patch(
            "backend.pipeline.orchestrator.validate_hv2_delivery",
            return_value={
                "technical_status": "passed",
                "effect_status": "retained",
                "effect_survived": True,
            },
        ) as validate_delivery, patch(
            "backend.pipeline.orchestrator.job_manager",
        ):
            result = run_pipeline(FakeJob(root), str(Path(root) / "input.mp4"))

        streaming.assert_called_once()
        visual_noise.assert_called_once()
        validate_delivery.assert_called_once()
        self.assertEqual(result["hide_mode"], "hide_video_2")
        self.assertEqual(result["delivery_validation"]["technical_status"], "passed")
        self.assertEqual(result["video_encode_passes"], 1)
        self.assertEqual(result["original"]["summary"]["status"], "not_applicable")


if __name__ == "__main__":
    unittest.main()
