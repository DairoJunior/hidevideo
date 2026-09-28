"""Regression tests for persisted experimental HV2 profiles and real media."""
import asyncio
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import numpy as np
from fastapi import HTTPException
from pydantic import ValidationError

from backend.api.routes_process import ProcessRequest, build_job_config, start_processing


class ProfileContractTests(unittest.TestCase):
    def test_regular_user_does_not_receive_technical_cards_in_html(self):
        from backend.auth.page_filter import render_index_html
        html = Path('frontend/index.html').read_text()
        user_html = render_index_html(html, SimpleNamespace(is_admin=False))
        admin_html = render_index_html(html, SimpleNamespace(is_admin=True))
        self.assertNotIn('id="hv2-test-evidence"', user_html)
        self.assertNotIn('DCT/QIM + ECC', user_html)
        self.assertIn('id="hv2-test-evidence"', admin_html)
        self.assertIn('name="hv2-robustness"', admin_html)

    def test_profile_is_persisted_and_visual_conflicts_are_normalized(self):
        config = build_job_config(ProcessRequest(
            video_id="test", hide_mode="hide_video_2", hv2_robustness="lsb_dct",
            lsb_affect_bits=3, lsb_intensity=0.1, face_attack=True,
            ocr_attack=True, visual_noise_enabled=True,
        ))
        self.assertEqual(config.get("hv2_robustness"), "lsb_dct")
        self.assertEqual(config["lsb_affect_bits"], 1)
        self.assertEqual(config["lsb_intensity"], 0.8)
        self.assertFalse(config["face_attack"])
        self.assertFalse(config["ocr_attack"])
        self.assertFalse(config["visual_noise_enabled"])
        self.assertEqual(config["hv2_signature_profile"]["seed"], 20260903)
        self.assertEqual(config["hv2_signature_profile"]["encoder_preset"], "medium")

    def test_unknown_profile_and_other_module_rejected(self):
        for mode, profile in [("hide_video_2", "unknown"), ("hide_video_1", "dct_qim_ecc")]:
            with self.subTest(mode=mode), self.assertRaises(ValidationError):
                ProcessRequest(video_id="test", hide_mode=mode, hv2_robustness=profile)

    def test_non_admin_cannot_submit_experimental_profile(self):
        user = SimpleNamespace(is_admin=False, effective_modules=lambda: ["hide_video_2"])
        for profile in ("lsb_dct", "dct_qim_ecc"):
            with self.subTest(profile=profile), self.assertRaises(HTTPException) as raised:
                asyncio.run(start_processing(ProcessRequest(
                    video_id="test", hide_mode="hide_video_2", hv2_robustness=profile,
                ), user))
            self.assertEqual(raised.exception.status_code, 403)


class SignatureTests(unittest.TestCase):
    def test_exact_frame_signature_and_no_false_positive_on_flat_frame(self):
        from backend.core.hv2_signature import SignatureTransform
        frame = np.full((240, 320, 3), 128, np.uint8)
        for profile, payload in [("lsb_dct", "HV2LSBD1"), ("dct_qim_ecc", "HV2QIME1")]:
            transform = SignatureTransform(profile)
            marked = transform(frame)
            report = transform.evaluate_frames([marked])
            self.assertTrue(report["payload_exact_match"])
            self.assertEqual(report["payload_recovered"], payload)
            self.assertFalse(transform.evaluate_frames([frame])["payload_exact_match"])
            if profile == "dct_qim_ecc":
                self.assertTrue(report["crc_valid"])
                self.assertEqual(report["spatial_replicas_per_bit"], 5)
        self.assertTrue(np.all(frame == 128), "input was mutated")

    def test_ecc_corrects_each_single_bit_error(self):
        from backend.core.hv2_signature import hamming74_encode, hamming74_decode
        self.assertEqual(hamming74_encode([1, 0, 1, 1]), [0, 1, 1, 0, 0, 1, 1])
        for index in range(7):
            code = [0, 1, 1, 0, 0, 1, 1]
            code[index] ^= 1
            self.assertEqual(hamming74_decode(code), ([1, 0, 1, 1], 1))

    def test_insufficient_capacity_fails_instead_of_silent_fallback(self):
        from backend.core.hv2_signature import SignatureTransform
        with self.assertRaisesRegex(ValueError, "blocos"):
            SignatureTransform("dct_qim_ecc")(np.zeros((32, 32, 3), np.uint8))

    def test_real_pipeline_encodes_decodes_and_preserves_audio(self):
        from backend.pipeline.orchestrator import run_pipeline
        with TemporaryDirectory() as directory:
            source = Path(directory) / "source.mp4"
            subprocess.run([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=320x240:r=8:d=1",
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
                subprocess.run(["ffmpeg", "-v", "error", "-i", str(job.output_video_path), "-f", "null", "-"], check=True)


if __name__ == "__main__":
    unittest.main()
