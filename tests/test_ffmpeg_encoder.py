import subprocess

import pytest


@pytest.mark.parametrize("result,expected", [
    ((0, " V....D h264_nvenc NVIDIA NVENC H.264 encoder\n", ""), "h264_nvenc"),
    ((0, " V....D libx264 H.264 encoder\n", ""), "libx264"),
    ((1, " V....D h264_nvenc NVIDIA NVENC H.264 encoder\n", "error"), "libx264"),
    ((0, " V....D other Encoder mentions h264_nvenc\n", ""), "libx264"),
])
def test_selection_requires_a_successful_exact_encoder_listing(result, expected):
    from backend.core.ffmpeg_encoder import select_video_encoder

    def runner(argv):
        assert argv[-2:] == ["-hide_banner", "-encoders"]
        return result

    assert select_video_encoder(gpu_enabled=True, runner=runner) == expected


def test_cpu_selection_never_probes():
    from backend.core.ffmpeg_encoder import select_video_encoder

    def runner(argv):
        pytest.fail("CPU execution must not probe NVENC")

    assert select_video_encoder(gpu_enabled=False, runner=runner) == "libx264"


@pytest.mark.parametrize("error", [FileNotFoundError("ffmpeg"), subprocess.TimeoutExpired("ffmpeg", 5)])
def test_probe_errors_fall_back_to_cpu(error):
    from backend.core.ffmpeg_encoder import select_video_encoder

    def runner(argv):
        raise error

    assert select_video_encoder(gpu_enabled=True, runner=runner) == "libx264"


def test_default_probe_is_bounded_and_cached(monkeypatch):
    from backend.core import ffmpeg_encoder

    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, " V....D h264_nvenc NVIDIA\n", "")

    monkeypatch.setattr(ffmpeg_encoder.subprocess, "run", run)
    ffmpeg_encoder._probe_default.cache_clear()
    try:
        assert ffmpeg_encoder.select_video_encoder(gpu_enabled=True) == "h264_nvenc"
        assert ffmpeg_encoder.select_video_encoder(gpu_enabled=True) == "h264_nvenc"
        assert len(calls) == 1
        assert 0 < calls[0][1]["timeout"] <= 5
        assert calls[0][1]["shell"] is False
    finally:
        ffmpeg_encoder._probe_default.cache_clear()


def test_fallback_metadata_distinguishes_gpu_request_from_actual_use():
    from backend.core.ffmpeg_encoder import encoder_metadata

    assert encoder_metadata("libx264", gpu_enabled=True) == {
        "video_encoder": "libx264",
        "gpu_acceleration_requested": True,
        "gpu_acceleration_used": False,
        "video_encoder_fallback": True,
    }
    assert encoder_metadata("h264_nvenc", gpu_enabled=True)["gpu_acceleration_used"] is True
    assert encoder_metadata("libx264", gpu_enabled=False)["video_encoder_fallback"] is False
