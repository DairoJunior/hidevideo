"""Encoder evidence survives the production edit/reprotection boundary."""

import io
from pathlib import Path
import subprocess
from types import SimpleNamespace

import numpy as np
import pytest

from backend.core import ffmpeg_encoder
from backend.pipeline import hv2_delivery
from backend.video_variations import ffmpeg_engine, hv2_reprotect
from backend.video_variations import pipeline as variations


def _job(tmp_path):
    job = SimpleNamespace(
        job_dir=tmp_path, output_video_path=tmp_path / "base.mp4",
        config={"hv2_variation_mode": "manual", "hv2_variation_template_ids": ["gelo"],
                "metadata_clean": False},
    )
    job.output_video_path.write_bytes(b"base")
    return job


@pytest.mark.parametrize(("gpu_enabled", "render_encoder", "final_encoder"), [
    (True, "h264_nvenc", "h264_nvenc"),
    (True, "libx264", "libx264"),
    (True, "h264_nvenc", "libx264"),
    (True, "libx264", "h264_nvenc"),
    (False, "libx264", "libx264"),
])
def test_production_variations_report_actual_edit_and_final_encoders(
    monkeypatch, tmp_path, gpu_enabled, render_encoder, final_encoder,
):
    # Only native media boundaries are replaced; all metadata producers and
    # variation orchestration run as in production.
    job = _job(tmp_path)
    monkeypatch.setenv("HIDEVIDEO_GPU_ACCELERATION", "1" if gpu_enabled else "0")
    selections = iter([render_encoder, final_encoder])
    monkeypatch.setattr(ffmpeg_encoder, "_probe_default", lambda: next(selections))
    monkeypatch.setattr(ffmpeg_engine, "get_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(hv2_delivery, "get_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(ffmpeg_engine, "probe_media", lambda _: ffmpeg_engine.MediaProbe(8, 8, 1, 1, False))
    monkeypatch.setattr(hv2_reprotect, "get_video_info", lambda _: {"fps": 1})
    monkeypatch.setattr(hv2_delivery, "get_video_sar", lambda _: "1:1")
    monkeypatch.setattr(hv2_delivery, "_prepare_audio_source", lambda *_: (None, False))
    monkeypatch.setattr(variations, "validate_variation", lambda *_: {"status": "not_available"})
    commands = []

    def render(command, **_kwargs):
        commands.append(command)
        Path(command[-1]).write_bytes(b"edited")
        return subprocess.CompletedProcess(command, 0, "", "")

    class Capture:
        def __init__(self, _path):
            self.frames = iter([np.zeros((8, 8, 3), dtype=np.uint8)])

        def isOpened(self):
            return True

        def get(self, property_id):
            return 1 if property_id == hv2_delivery.cv2.CAP_PROP_FRAME_COUNT else 8

        def read(self):
            frame = next(self.frames, None)
            return frame is not None, frame

        def release(self):
            pass

    class Encoder:
        def __init__(self, command, **_kwargs):
            commands.append(command)
            self.command = command
            self.stdin = io.BytesIO()

        def wait(self, timeout):
            Path(self.command[-1]).write_bytes(b"reprotected")
            return 0

    monkeypatch.setattr(ffmpeg_engine.subprocess, "run", render)
    monkeypatch.setattr(hv2_delivery.cv2, "VideoCapture", Capture)
    monkeypatch.setattr(hv2_delivery.subprocess, "Popen", Encoder)
    base = {"video_encoder": "base-encoder", "gpu_acceleration_used": False}

    result = variations.run_hv2_variations(job, base, lambda *_: None)

    item = result["variations"][0]
    assert item["state"] == "completed"
    assert [command[command.index("-c:v") + 1] for command in commands] == [render_encoder, final_encoder]
    assert result["video_encoder"] == "base-encoder"
    assert result["gpu_acceleration_used"] is False
    assert item["video_encoder"] == final_encoder
    assert item["gpu_acceleration_requested"] is gpu_enabled
    assert item["gpu_acceleration_used"] is (final_encoder == "h264_nvenc")
    assert item["video_encoder_fallback"] is (gpu_enabled and final_encoder == "libx264")
    for stage, encoder in (("render", render_encoder), ("reprotection", final_encoder)):
        assert item["admin_diagnostics"][stage] == {
            "video_encoder": encoder,
            "gpu_acceleration_requested": gpu_enabled,
            "gpu_acceleration_used": encoder == "h264_nvenc",
            "video_encoder_fallback": gpu_enabled and encoder == "libx264",
        }


@pytest.mark.parametrize("render_evidence", [None, {"video_encoder": "h264_nvenc"}])
def test_uninstrumented_reprotection_never_inherits_base_or_edit_encoder_claims(monkeypatch, tmp_path, render_evidence):
    job = _job(tmp_path)
    monkeypatch.setenv("HIDEVIDEO_GPU_ACCELERATION", "1")

    def render(_profile, _source, destination, _seed, timeout_seconds):
        destination.write_bytes(b"edited")
        return render_evidence

    def reconstruct(**kwargs):
        Path(kwargs["output_path"]).write_bytes(b"reprotected")
        return kwargs["output_path"], [], []

    monkeypatch.setattr(variations, "render_edit_intermediate", render)
    monkeypatch.setattr(hv2_reprotect, "get_video_info", lambda _: {"fps": 1})
    monkeypatch.setattr(hv2_reprotect, "reconstruct_hv2_streaming", reconstruct)
    monkeypatch.setattr(variations, "validate_variation", lambda *_: {"status": "not_available"})

    result = variations.run_hv2_variations(
        job, {"video_encoder": "h264_nvenc", "gpu_acceleration_used": True}, lambda *_: None,
    )

    item = result["variations"][0]
    assert item["state"] == "completed"
    if render_evidence:
        assert item["admin_diagnostics"]["render"] == {"video_encoder": "h264_nvenc"}
    else:
        assert "render" not in item["admin_diagnostics"]
    assert "reprotection" not in item["admin_diagnostics"]
    for key in ("video_encoder", "gpu_acceleration_requested", "gpu_acceleration_used", "video_encoder_fallback"):
        assert key not in item
