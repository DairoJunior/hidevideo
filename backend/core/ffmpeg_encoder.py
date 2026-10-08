"""Opt-in FFmpeg H.264 selection with a bounded, process-local probe."""

from functools import lru_cache
import logging
import os
import subprocess
from typing import Callable, Optional, Tuple

from backend.core.ffmpeg_path import get_ffmpeg

logger = logging.getLogger(__name__)
ProbeRunner = Callable[[list], Tuple[int, str, str]]


def gpu_acceleration_enabled() -> bool:
    """Only an explicit worker-scoped signal enables hardware selection."""
    return os.environ.get("HIDEVIDEO_GPU_ACCELERATION") == "1"


def _run_probe(argv: list) -> Tuple[int, str, str]:
    result = subprocess.run(
        argv, capture_output=True, text=True, timeout=5, shell=False,
    )
    return result.returncode, result.stdout, result.stderr


def _probe(runner: ProbeRunner) -> str:
    try:
        code, stdout, _stderr = runner([get_ffmpeg(), "-hide_banner", "-encoders"])
        if code == 0:
            for line in stdout.splitlines():
                fields = line.split()
                if len(fields) >= 2 and fields[0].startswith("V") and fields[1] == "h264_nvenc":
                    return "h264_nvenc"
    except Exception as exc:
        logger.warning("NVENC encoder probe failed; using libx264: %s", exc)
    return "libx264"


@lru_cache(maxsize=1)
def _probe_default() -> str:
    return _probe(_run_probe)


def select_video_encoder(*, gpu_enabled: bool, runner: Optional[ProbeRunner] = None) -> str:
    """Select NVENC only for an opted-in worker and a successful encoder probe.

    The production probe is cached, including failures. Injected runners are
    uncached so callers can test availability independently of host state.
    An encoder listing checks FFmpeg build support; a missing NVIDIA runtime
    will still fail the render rather than claim a successful GPU encode.
    """
    if not gpu_enabled:
        return "libx264"
    return _probe_default() if runner is None else _probe(runner)


def video_encoder_options(video_encoder: str, *, cpu_preset: str = "veryfast") -> list:
    """Keep CPU options unchanged; use NVENC constant-quality VBR options."""
    if video_encoder == "h264_nvenc":
        preset = "p6" if cpu_preset == "slow" else "p4"
        return ["-c:v", video_encoder, "-preset", preset, "-rc", "vbr", "-cq", "18", "-b:v", "0"]
    if video_encoder != "libx264":
        raise ValueError(f"Unsupported video encoder: {video_encoder}")
    return ["-c:v", "libx264", "-preset", cpu_preset, "-crf", "18"]


def encoder_metadata(video_encoder: str, *, gpu_enabled: bool) -> dict:
    """Describe actual selection separately from the worker's GPU intent."""
    return {
        "video_encoder": video_encoder,
        "gpu_acceleration_requested": bool(gpu_enabled),
        "gpu_acceleration_used": video_encoder == "h264_nvenc",
        "video_encoder_fallback": bool(gpu_enabled and video_encoder == "libx264"),
    }
