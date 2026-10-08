"""Acceleration diagnostics must describe the successful encode, not host intent."""

import io
import os
from pathlib import Path

import numpy as np
import pytest

from backend.core import ffmpeg_encoder
from backend.core.job_manager import Job
from backend.pipeline import hv2_delivery, orchestrator
from backend.workers import runner


@pytest.mark.parametrize("worker_class, expected", [
    ("gpu-video", "1"), ("cpu-video", None), ("model-lab", None), (None, None),
])
def test_worker_scopes_gpu_intent_and_preserves_actual_pipeline_metadata(monkeypatch, tmp_path, worker_class, expected):
    monkeypatch.setenv("HIDEVIDEO_GPU_ACCELERATION", "stale")
    job = Job(job_id="diagnostics", video_id="source", owner_id="owner", config={"hide_mode": "hide_video_2"})

    class Jobs:
        def claim_next(self, *_args, **_kwargs): return job
        def renew_lease(self, *_args): return True
        def complete_owned(self, *_args, **artifact):
            self.payload = artifact["payload"]
            return True

    class Uploads:
        def get(self, _id): return {"object_key": "input"}

    class Store:
        def download_file(self, _key, path): Path(path).write_bytes(b"input")
        def put_file(self, _key, _path): pass

    def pipeline(_job, _source, workspace):
        assert os.environ.get("HIDEVIDEO_GPU_ACCELERATION") == expected
        output = workspace / "output.mp4"
        output.write_bytes(b"result")
        encoder = ffmpeg_encoder.select_video_encoder(gpu_enabled=ffmpeg_encoder.gpu_acceleration_enabled())
        return {"output_path": str(output), **ffmpeg_encoder.encoder_metadata(encoder, gpu_enabled=expected == "1")}

    monkeypatch.setattr(ffmpeg_encoder, "_probe_default", lambda: "h264_nvenc")
    jobs = Jobs()
    worker = runner.WorkerRunner(worker_id="worker", worker_class=worker_class, job_repository=jobs,
                                 upload_repository=Uploads(), object_store=Store(), pipeline=pipeline,
                                 workspace_root=tmp_path)
    assert worker.run_once()
    assert jobs.payload["worker_class"] == (worker_class or "legacy")
    assert jobs.payload["video_encoder"] == ("h264_nvenc" if expected == "1" else "libx264")
    assert jobs.payload["gpu_acceleration_used"] is (expected == "1")
    assert os.environ["HIDEVIDEO_GPU_ACCELERATION"] == "stale"


@pytest.mark.parametrize("worker_class, expected", [("gpu-video", "1"), ("cpu-video", None), ("model-lab", None)])
def test_worker_environment_clears_inherited_acceleration_for_non_video_gpu_workers(monkeypatch, worker_class, expected):
    monkeypatch.setenv("HIDEVIDEO_GPU_ACCELERATION", "1")
    runner._configure_worker_environment(None, worker_class)
    assert os.environ.get("HIDEVIDEO_GPU_ACCELERATION") == expected


def _stub_media(monkeypatch, tmp_path, selected_encoder):
    frame = np.zeros((8, 16, 3), dtype=np.uint8)
    monkeypatch.setattr(ffmpeg_encoder, "_probe_default", lambda: selected_encoder)

    class Capture:
        def __init__(self): self.frames = iter([frame])
        def isOpened(self): return True
        def get(self, prop):
            return {hv2_delivery.cv2.CAP_PROP_FRAME_COUNT: 1, hv2_delivery.cv2.CAP_PROP_FRAME_WIDTH: 16,
                    hv2_delivery.cv2.CAP_PROP_FRAME_HEIGHT: 8}[prop]
        def read(self):
            item = next(self.frames, None)
            return item is not None, item
        def release(self): pass

    commands = []

    class Process:
        def __init__(self, command, **_kwargs):
            commands.append(command)
            Path(command[-1]).write_bytes(b"encoded")
            self.stdin = io.BytesIO()
        def wait(self, **_kwargs): return 0
        def poll(self): return 0

    monkeypatch.setattr(hv2_delivery.cv2, "VideoCapture", lambda _: Capture())
    monkeypatch.setattr(hv2_delivery, "get_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(hv2_delivery.subprocess, "Popen", Process)
    monkeypatch.setattr(hv2_delivery, "_prepare_audio_source", lambda *_: (None, False))
    monkeypatch.setattr(hv2_delivery, "get_video_sar", lambda _: None)
    monkeypatch.setattr(orchestrator, "get_video_info", lambda _: {"fps": 25, "width": 16, "height": 8, "total_frames": 1})
    monkeypatch.setattr(orchestrator, "create_attack", lambda _: type("Attack", (), {"perturb_frames": lambda self, frames: frames})())
    monkeypatch.setattr(orchestrator, "validate_hv2_delivery", lambda **_: {"valid": True})
    job = Job(job_id="encode", video_id="source", workspace_root=tmp_path, config={
        "hide_mode": "hide_video_2", "quality": "vps_cpu", "metadata_clean": False,
    })
    return job, commands, frame


@pytest.mark.parametrize("gpu_enabled, available, expected, fallback", [
    ("1", "h264_nvenc", "h264_nvenc", False), ("1", "libx264", "libx264", True),
    ("0", "h264_nvenc", "libx264", False),
])
def test_hv2_streaming_result_reports_encoder_from_successful_command(monkeypatch, tmp_path, gpu_enabled, available, expected, fallback):
    monkeypatch.setenv("HIDEVIDEO_GPU_ACCELERATION", gpu_enabled)
    job, commands, _ = _stub_media(monkeypatch, tmp_path, available)
    result = orchestrator.run_pipeline(job, "source.mp4", manage_job_lifecycle=False)
    assert commands[0][commands[0].index("-c:v") + 1] == expected
    assert result["video_encoder"] == expected
    assert result["gpu_acceleration_used"] is (expected == "h264_nvenc")
    assert result["video_encoder_fallback"] is fallback


def test_gpu_worker_classic_hv2_never_reports_nvenc_for_cpu_reconstruction(monkeypatch, tmp_path):
    monkeypatch.setenv("HIDEVIDEO_GPU_ACCELERATION", "1")
    job, _, frame = _stub_media(monkeypatch, tmp_path, "h264_nvenc")
    job.config["face_attack"] = True
    monkeypatch.setattr(orchestrator, "extract_frames", lambda _: iter([(0, frame)]))
    monkeypatch.setattr(orchestrator, "classify_frames", lambda *_args, **_kwargs: {"yolo": [], "clip": []})
    monkeypatch.setattr(orchestrator, "format_classification_summary", lambda _: {})
    monkeypatch.setattr(orchestrator, "reconstruct_from_frames", lambda *_args, **_kwargs: job.output_video_path.write_bytes(b"cpu h264"))
    result = orchestrator.run_pipeline(job, "source.mp4", manage_job_lifecycle=False)
    assert result["video_encoder"] == "libx264"
    assert result["gpu_acceleration_requested"] is True
    assert result["gpu_acceleration_used"] is False
    assert result["video_encoder_fallback"] is True
