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
    def test_robust_hv2_preserves_configured_yolo_and_clip_weights_for_selected_processors(self):
        frame = np.zeros((8, 8, 3), dtype=np.uint8)
        attack_configs = []

        class NoOpAttack:
            def perturb_frames(self, frames):
                return frames

        class Signature:
            def __init__(self, _profile):
                pass

            def __call__(self, value):
                return value

            def evaluate_video(self, _path, _indices):
                return {"payload_exact_match": True, "crc_valid": True}

        def create(config):
            attack_configs.append(dict(config))
            return NoOpAttack()

        def reconstruct(**kwargs):
            kwargs["apply_fn"](frame)
            Path(kwargs["output_path"]).write_bytes(b"mp4")
            return kwargs["output_path"], [frame], [0]

        with TemporaryDirectory() as root:
            job = FakeJob(root)
            job.config.update({
                "hv2_robustness": "dct_qim_ecc",
                "ocr_attack": True,
                "face_attack": True,
                "lambda_yolo": 0.7,
                "lambda_clip": 0.3,
                "visual_noise_enabled": False,
            })
            with patch(
                "backend.pipeline.orchestrator.get_video_info",
                return_value={
                    "fps": 30.0, "width": 8, "height": 8,
                    "total_frames": 1, "duration_sec": 1 / 30,
                },
            ), patch(
                "backend.pipeline.orchestrator.create_attack",
                side_effect=create,
            ), patch(
                "backend.core.hv2_signature.SignatureTransform",
                Signature,
            ), patch(
                "backend.pipeline.orchestrator.reconstruct_hv2_streaming",
                side_effect=reconstruct,
            ), patch(
                "backend.pipeline.orchestrator.validate_hv2_delivery",
                return_value={"technical_status": "passed", "effect_status": "retained"},
            ), patch(
                "backend.pipeline.orchestrator.job_manager",
            ):
                run_pipeline(job, str(Path(root) / "input.mp4"))

        processor_config = next(
            config for config in attack_configs
            if config["hide_mode"] == "hide_video_1"
        )
        self.assertEqual(processor_config["lambda_yolo"], 0.7)
        self.assertEqual(processor_config["lambda_clip"], 0.3)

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

    def test_audio_execution_comes_from_measured_transform_evidence(self):
        frame = np.zeros((8, 8, 3), dtype=np.uint8)

        def fake_stream(**kwargs):
            kwargs["apply_fn"](frame)
            kwargs["audio_metadata_out"].update({
                "status": "applied",
                "modes": ["phase"],
                "changed_sample_ratio": 0.42,
                "rms_ratio": 1.0,
                "output_peak": 0.4,
            })
            return kwargs["output_path"], [frame], [0]

        with TemporaryDirectory() as root:
            job = FakeJob(root)
            job.config.update(audio_perturb=True, audio_mode="phase")
            with patch(
                "backend.pipeline.orchestrator.get_video_info",
                return_value={"fps": 30.0, "width": 8, "height": 8, "total_frames": 1},
            ), patch(
                "backend.pipeline.orchestrator.create_attack", return_value=FakeAttack(),
            ), patch(
                "backend.pipeline.orchestrator.reconstruct_hv2_streaming", side_effect=fake_stream,
            ), patch(
                "backend.pipeline.orchestrator.validate_hv2_delivery",
                return_value={"technical_status": "passed", "effect_status": "retained"},
            ), patch("backend.pipeline.orchestrator.job_manager"):
                result = run_pipeline(job, str(Path(root) / "input.mp4"))

        self.assertEqual(result["audio_perturbation"]["status"], "applied")
        self.assertEqual(result["audio_perturbation"]["changed_sample_ratio"], 0.42)
        self.assertIn("audio_perturbation", result["module_execution"]["executed"])

    def test_requested_audio_without_an_applicable_track_is_not_marked_executed(self):
        frame = np.zeros((8, 8, 3), dtype=np.uint8)

        def fake_stream(**kwargs):
            kwargs["apply_fn"](frame)
            kwargs["audio_metadata_out"].update({
                "status": "not_applied", "reason": "no_audio_stream",
            })
            return kwargs["output_path"], [frame], [0]

        with TemporaryDirectory() as root:
            job = FakeJob(root)
            job.config.update(audio_perturb=True, audio_mode="phase")
            with patch(
                "backend.pipeline.orchestrator.get_video_info",
                return_value={"fps": 30.0, "width": 8, "height": 8, "total_frames": 1},
            ), patch(
                "backend.pipeline.orchestrator.create_attack", return_value=FakeAttack(),
            ), patch(
                "backend.pipeline.orchestrator.reconstruct_hv2_streaming", side_effect=fake_stream,
            ), patch(
                "backend.pipeline.orchestrator.validate_hv2_delivery",
                return_value={"technical_status": "passed", "effect_status": "retained"},
            ), patch("backend.pipeline.orchestrator.job_manager"):
                result = run_pipeline(job, str(Path(root) / "input.mp4"))

        self.assertEqual(result["audio_perturbation"]["reason"], "no_audio_stream")
        self.assertIn("audio_perturbation", result["module_execution"]["requested"])
        self.assertNotIn("audio_perturbation", result["module_execution"]["executed"])

    def test_failed_requested_metadata_is_not_executed_and_marks_partial_delivery(self):
        frame = np.zeros((8, 8, 3), dtype=np.uint8)
        observed = {}

        def fake_stream(**kwargs):
            kwargs["apply_fn"](frame)
            Path(kwargs["output_path"]).write_bytes(b"mp4")
            return kwargs["output_path"], [frame], [0]

        def metadata(_source, _destination, **kwargs):
            observed.update(kwargs)
            return {"success": False, "mode": kwargs["mode"]}

        with TemporaryDirectory() as root:
            job = FakeJob(root)
            job.config.update(
                metadata_clean=True,
                metadata_mode="simulate_mobile",
                metadata_seed=73,
                metadata_include_location=True,
                visual_noise_enabled=False,
            )
            with patch(
                "backend.pipeline.orchestrator.get_video_info",
                return_value={"fps": 30.0, "width": 8, "height": 8, "total_frames": 1},
            ), patch(
                "backend.pipeline.orchestrator.create_attack", return_value=FakeAttack(),
            ), patch(
                "backend.pipeline.orchestrator.reconstruct_hv2_streaming", side_effect=fake_stream,
            ), patch(
                "backend.pipeline.orchestrator.process_metadata", side_effect=metadata,
            ), patch(
                "backend.pipeline.orchestrator.validate_hv2_delivery",
                return_value={
                    "technical_status": "passed", "effect_status": "retained",
                    "effect_survived": True,
                },
            ), patch("backend.pipeline.orchestrator.job_manager"):
                result = run_pipeline(job, str(Path(root) / "input.mp4"), manage_job_lifecycle=False)

        self.assertEqual(observed["seed"], 73)
        self.assertTrue(observed["include_location"])
        self.assertIn("metadata", result["module_execution"]["requested"])
        self.assertNotIn("metadata", result["module_execution"]["executed"])
        self.assertEqual(result["delivery_status"], "partial_success")
        self.assertIn("metadata_not_applied", result["delivery_issues"])

    def test_robust_hv2_composes_every_selected_frame_module_before_signature(self):
        frame = np.zeros((240, 320, 3), dtype=np.uint8)
        events = []

        class RecordingAttack:
            def perturb_frames(self, frames):
                events.append("lsb")
                return frames

        class RecordingSignature:
            def __init__(self, _profile):
                pass

            def __call__(self, value):
                events.append("signature")
                return value

            def evaluate_video(self, _path, _indices):
                return {"payload_exact_match": True, "crc_valid": True}

        def fake_stream(**kwargs):
            kwargs["apply_fn"](frame)
            Path(kwargs["output_path"]).write_bytes(b"mp4")
            return kwargs["output_path"], [frame], [0]

        with TemporaryDirectory() as root:
            job = FakeJob(root)
            job.config.update({
                "hv2_robustness": "dct_qim_ecc",
                "lsb_intensity": 0.8,
                "visual_noise_enabled": True,
            })
            with patch(
                "backend.pipeline.orchestrator.get_video_info",
                return_value={
                    "fps": 30.0, "width": 320, "height": 240,
                    "total_frames": 48, "duration_sec": 1.6,
                },
            ), patch(
                "backend.pipeline.orchestrator.create_attack",
                return_value=RecordingAttack(),
            ), patch(
                "backend.core.hv2_signature.SignatureTransform",
                RecordingSignature,
            ), patch(
                "backend.pipeline.orchestrator.reconstruct_hv2_streaming",
                side_effect=fake_stream,
            ), patch(
                "backend.pipeline.orchestrator.visual_noise_from_config",
                side_effect=lambda value, _config: events.append("visual_noise") or value,
            ), patch(
                "backend.pipeline.orchestrator.validate_hv2_delivery",
                return_value={"technical_status": "passed", "effect_status": "retained"},
            ), patch(
                "backend.pipeline.orchestrator.job_manager",
            ):
                result = run_pipeline(job, str(Path(root) / "input.mp4"))

        self.assertEqual(events, ["lsb", "visual_noise", "signature"])
        self.assertEqual(
            result["module_execution"]["executed"],
            ["lsb", "visual_noise", "robust_signature"],
        )
        self.assertEqual(
            set(result["processing_times_ms"]),
            {
                "frame_modules_and_encode",
                "metadata",
                "delivery_validation",
                "signature_validation",
                "total",
            },
        )
        self.assertTrue(all(
            value >= 0 for value in result["processing_times_ms"].values()
        ))


if __name__ == "__main__":
    unittest.main()
