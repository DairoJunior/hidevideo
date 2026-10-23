"""Regression tests for persisted experimental HV2 profiles and real media."""
import asyncio
import subprocess
import unittest
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import numpy as np
from fastapi import HTTPException
from pydantic import ValidationError

from backend.api.routes_process import ProcessRequest, build_job_config, start_processing
from backend.core.ffmpeg_path import get_ffmpeg


class ProfileContractTests(unittest.TestCase):
    def test_regular_user_does_not_receive_technical_cards_in_html(self):
        from backend.auth.page_filter import render_index_html
        html = Path('frontend/index.html').read_text()
        user_html = render_index_html(html, SimpleNamespace(is_admin=False))
        admin_html = render_index_html(html, SimpleNamespace(is_admin=True))
        self.assertNotIn('id="hv2-test-evidence"', user_html)
        self.assertNotIn('DCT/QIM + ECC', user_html)
        self.assertNotIn('id="lsb-intensity-slider"', user_html)
        self.assertNotIn('id="hv2-advanced-config"', user_html)
        self.assertNotIn('id="hv2-ocr-attack-toggle"', user_html)
        self.assertIn('id="hv2-test-evidence"', admin_html)
        self.assertIn('name="hv2-robustness"', admin_html)
        self.assertIn('id="lsb-intensity-slider"', admin_html)
        self.assertIn('id="hv2-advanced-config"', admin_html)

    def test_profile_is_persisted_without_silently_disabling_requested_modules(self):
        config = build_job_config(ProcessRequest(
            video_id="test", hide_mode="hide_video_2", hv2_robustness="lsb_dct",
            lsb_affect_bits=3, lsb_intensity=0.1, face_attack=True,
            ocr_attack=True, visual_noise_enabled=True,
        ), is_admin=True)
        self.assertEqual(config.get("hv2_robustness"), "lsb_dct")
        self.assertEqual(config["lsb_affect_bits"], 3)
        self.assertEqual(config["lsb_intensity"], 0.1)
        self.assertTrue(config["face_attack"])
        self.assertTrue(config["ocr_attack"])
        self.assertTrue(config["visual_noise_enabled"])
        self.assertEqual(config["hv2_signature_profile"]["seed"], 20260903)
        self.assertEqual(config["hv2_signature_profile"]["encoder_preset"], "medium")
        self.assertFalse(config["hv2_signature_profile"]["with_lsb"])

    def test_unknown_profile_and_other_module_rejected(self):
        for mode, profile in [("hide_video_2", "unknown"), ("hide_video_1", "dct_qim_ecc")]:
            with self.subTest(mode=mode), self.assertRaises(ValidationError):
                ProcessRequest(video_id="test", hide_mode=mode, hv2_robustness=profile)

    def test_non_admin_technical_profile_is_server_owned_and_not_rejected(self):
        user = SimpleNamespace(is_admin=False, effective_modules=lambda: ["hide_video_2"])
        with patch(
            "backend.api.routes_process.file_store.get_file",
            return_value=None,
        ):
            for profile in ("lsb_dct", "dct_qim_ecc"):
                with self.subTest(profile=profile), self.assertRaises(HTTPException) as raised:
                    asyncio.run(start_processing(ProcessRequest(
                        video_id="test", hide_mode="hide_video_2", hv2_robustness=profile,
                    ), user))
                self.assertEqual(raised.exception.status_code, 404)

    def test_non_admin_hv2_uses_robust_profile_and_ignores_technical_overrides(self):
        config = build_job_config(ProcessRequest(
            video_id="test",
            hide_mode="hide_video_2",
            hv2_robustness="classic",
            lsb_mode="embed",
            lsb_intensity=0.1,
            lsb_affect_bits=3,
            ocr_attack=True,
            face_attack=True,
            face_validation=True,
            compression_robust=True,
            hash_attack=True,
            embedding_diversity=True,
            visual_noise_enabled=True,
            audio_perturb=True,
            metadata_clean=True,
        ), is_admin=False)

        self.assertEqual(config["hv2_robustness"], "dct_qim_ecc")
        self.assertFalse(config["ocr_attack"])
        self.assertFalse(config["face_attack"])
        self.assertFalse(config["face_validation"])
        self.assertFalse(config["compression_robust"])
        self.assertFalse(config["hash_attack"])
        self.assertFalse(config["embedding_diversity"])
        self.assertTrue(config["visual_noise_enabled"])
        self.assertTrue(config["audio_perturb"])
        self.assertTrue(config["metadata_clean"])

    def test_independent_face_validation_is_admin_only(self):
        user = SimpleNamespace(is_admin=False, effective_modules=lambda: ["hide_video_2"])

        with self.assertRaises(HTTPException) as raised:
            asyncio.run(start_processing(ProcessRequest(
                video_id="test", hide_mode="hide_video_2", face_validation=True,
            ), user))

        self.assertEqual(raised.exception.status_code, 403)
        self.assertIn("validação", str(raised.exception.detail).lower())

    def test_independent_face_validation_is_limited_to_hv2_and_hv7(self):
        for mode in ("hide_video_1", "hide_video_3", "hide_video_4", "hide_image_1"):
            with self.subTest(mode=mode), self.assertRaises(ValidationError):
                ProcessRequest(video_id="test", hide_mode=mode, face_validation=True)


class SignatureTests(unittest.TestCase):
    def test_exact_frame_signature_and_no_false_positive_on_flat_frame(self):
        from backend.core.hv2_signature import SignatureTransform
        frame = np.full((240, 320, 3), 128, np.uint8)
        for profile, payload in [("lsb_dct", "HV2LSBD1"), ("dct_qim_ecc", "HV2QIME1")]:
            transform = SignatureTransform(profile)
            frame_count = transform.profile.temporal_groups
            marked = [transform(frame) for _ in range(frame_count)]
            report = transform.evaluate_frames(marked)
            self.assertTrue(report["payload_exact_match"])
            self.assertEqual(report["payload_recovered"], payload)
            self.assertFalse(
                transform.evaluate_frames([frame] * frame_count)["payload_exact_match"]
            )
            if profile == "dct_qim_ecc":
                self.assertTrue(report["crc_valid"])
                self.assertEqual(report["spatial_replicas_per_bit"], 1)
        self.assertTrue(np.all(frame == 128), "input was mutated")

    def test_unmarked_lsb_profile_reports_binary_payload_as_safe_hex(self):
        from backend.core.hv2_signature import SignatureTransform
        frame = np.full((240, 320, 3), 128, np.uint8)
        transform = SignatureTransform("lsb_dct")

        report = transform.evaluate_frames(
            [frame] * transform.profile.temporal_groups
        )

        self.assertFalse(report["payload_exact_match"])
        self.assertEqual(report["payload_recovered"], "0000000000000000")
        self.assertNotIn("\x00", report["payload_recovered"])

    def test_ecc_corrects_each_single_bit_error(self):
        from backend.core.hv2_signature import hamming74_encode, hamming74_decode
        self.assertEqual(hamming74_encode([1, 0, 1, 1]), [0, 1, 1, 0, 0, 1, 1])
        for index in range(7):
            code = [0, 1, 1, 0, 0, 1, 1]
            code[index] ^= 1
            self.assertEqual(hamming74_decode(code), ([1, 0, 1, 1], 1))

    def test_insufficient_capacity_fails_instead_of_silent_fallback(self):
        from backend.core.hv2_signature import SignatureTransform
        with self.assertRaisesRegex(ValueError, "coeficientes"):
            SignatureTransform("dct_qim_ecc")(np.zeros((8, 8, 3), np.uint8))

    def test_robust_profile_keeps_frame_psnr_above_quality_floor(self):
        import math
        from backend.core.hv2_signature import SignatureTransform

        frame = np.random.default_rng(3).integers(
            16, 240, (360, 640, 3), dtype=np.uint8
        )
        transform = SignatureTransform("dct_qim_ecc")
        for _ in range(transform.profile.temporal_groups):
            marked = transform(frame)
            delta = marked.astype(np.float64) - frame.astype(np.float64)
            mse = float(np.mean(delta * delta))
            psnr = 20.0 * math.log10(255.0 / math.sqrt(mse))
            self.assertGreaterEqual(psnr, 30.0)

    def test_real_pipeline_encodes_decodes_and_preserves_audio(self):
        from backend.pipeline.orchestrator import run_pipeline
        with TemporaryDirectory() as directory:
            source = Path(directory) / "source.mp4"
            subprocess.run([
                get_ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=320x240:r=8:d=1",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(source),
            ], check=True)
            for profile in ("lsb_dct", "dct_qim_ecc"):
                config = build_job_config(ProcessRequest(video_id="test", hide_mode="hide_video_2", hv2_robustness=profile))
                job = SimpleNamespace(job_id="test-" + profile, config=config, output_video_path=Path(directory) / (profile + ".mp4"))
                result = run_pipeline(job, str(source), manage_job_lifecycle=False)
                self.assertTrue(result["hv2_robustness"]["payload_exact_match"])
                self.assertTrue(result["delivery_validation"]["audio_preserved"])
                self.assertGreater(job.output_video_path.stat().st_size, 0)
                subprocess.run([get_ffmpeg(), "-v", "error", "-i", str(job.output_video_path), "-f", "null", "-"], check=True)

    def test_real_pipeline_applies_and_reports_audio_perturbation(self):
        from backend.pipeline.orchestrator import run_pipeline

        with TemporaryDirectory() as directory:
            source = Path(directory) / "source-audio.mp4"
            subprocess.run([
                get_ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
                "color=c=gray:s=320x240:r=8:d=1",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                "-shortest", str(source),
            ], check=True)
            config = build_job_config(ProcessRequest(
                video_id="test",
                hide_mode="hide_video_2",
                hv2_robustness="dct_qim_ecc",
                audio_perturb=True,
                audio_mode="phase",
                audio_intensity=0.65,
            ))
            job = SimpleNamespace(
                job_id="test-audio-evidence",
                config=config,
                output_video_path=Path(directory) / "perturbed-audio.mp4",
            )

            result = run_pipeline(job, str(source), manage_job_lifecycle=False)

            evidence = result["audio_perturbation"]
            self.assertEqual(evidence["status"], "applied")
            self.assertGreater(evidence["changed_sample_ratio"], 0)
            self.assertGreaterEqual(evidence["rms_ratio"], 0.95)
            self.assertLessEqual(evidence["rms_ratio"], 1.05)
            self.assertLessEqual(evidence["output_peak"], 0.98)
            self.assertIn("audio_perturbation", result["module_execution"]["executed"])
            subprocess.run([
                get_ffmpeg(), "-v", "error", "-xerror", "-i",
                str(job.output_video_path), "-f", "null", "-",
            ], check=True)

    def test_robust_profile_survives_two_severe_h264_reencodes(self):
        from backend.core.hv2_signature import SignatureTransform
        from backend.core.video_io import get_video_info
        from backend.pipeline.hv2_delivery import select_hv2_sample_indices
        from backend.pipeline.orchestrator import run_pipeline

        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "dynamic-source.mp4"
            subprocess.run([
                get_ffmpeg(), "-v", "error",
                "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24:duration=2",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                "-pix_fmt", "yuv420p", str(source),
            ], check=True)

            source_info = get_video_info(str(source))
            unmarked_report = SignatureTransform("dct_qim_ecc").evaluate_video(
                source,
                select_hv2_sample_indices(source_info["total_frames"], 48),
            )
            self.assertFalse(unmarked_report["profile_correlation_match"])
            self.assertFalse(unmarked_report["payload_exact_match"])

            config = build_job_config(ProcessRequest(
                video_id="test",
                hide_mode="hide_video_2",
                hv2_robustness="dct_qim_ecc",
            ))
            delivered = root / "delivered.mp4"
            job = SimpleNamespace(
                job_id="test-severe-reencode",
                config=config,
                output_video_path=delivered,
            )
            run_pipeline(job, str(source), manage_job_lifecycle=False)

            previous = delivered
            for pass_number in (1, 2):
                recoded = root / f"reencoded-{pass_number}.mp4"
                subprocess.run([
                    get_ffmpeg(), "-v", "error", "-i", str(previous),
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "35",
                    "-pix_fmt", "yuv420p", "-an", "-y", str(recoded),
                ], check=True)
                previous = recoded

            video_info = get_video_info(str(previous))
            report = SignatureTransform("dct_qim_ecc").evaluate_video(
                previous,
                select_hv2_sample_indices(video_info["total_frames"], 48),
            )
            self.assertTrue(report["payload_exact_match"], report)
            self.assertTrue(report["crc_valid"], report)


if __name__ == "__main__":
    unittest.main()
