"""Seeded static-cover planning, disk preflight, and FFmpeg rendering."""

from dataclasses import dataclass
import math
from pathlib import Path
import random
import shutil
import subprocess
import tempfile

from backend.core.ffmpeg_path import get_ffmpeg
from backend.core.ffmpeg_encoder import (
    gpu_acceleration_enabled,
    select_video_encoder,
    video_encoder_options,
)


@dataclass(frozen=True)
class StaticCoverPlan:
    timestamp: float
    crop_x_ratio: float
    crop_y_ratio: float
    duration_seconds: int


class InsufficientVariationDisk(RuntimeError):
    def __init__(self, required_bytes: int, free_bytes: int):
        super().__init__("insufficient_variation_disk")
        self.code = "insufficient_variation_disk"
        self.required_bytes = required_bytes
        self.free_bytes = free_bytes


def plan_static_cover(probe, seed: int) -> StaticCoverPlan:
    rng = random.Random(seed)
    return StaticCoverPlan(
        timestamp=rng.uniform(0.1 * probe.duration, 0.9 * probe.duration),
        crop_x_ratio=rng.uniform(0, 0.4),
        crop_y_ratio=rng.uniform(0, 0.4),
        duration_seconds=rng.choice((600, 900, 1500)),
    )


def estimate_required_bytes(source_size: int, probe, plans: list) -> int:
    """Estimate peak workspace usage, including transient files and 25% margin."""
    duration = max(float(probe.duration), 0.001)
    required = source_size
    for item in plans:
        template_id = item.get("template_id")
        if template_id == "capa_estatica":
            cover = item.get("static_cover_plan") or item.get("cover_plan") or item
            if isinstance(cover, dict):
                static_duration = int(cover.get("duration_seconds", 1500))
            else:
                static_duration = int(getattr(cover, "duration_seconds", 1500))
            duration_ratio = (duration + 2 * static_duration) / duration
            required += source_size * (duration_ratio + 1.0)
        else:
            required += source_size * 2
    return int(math.ceil(required * 1.25))


def ensure_disk_capacity(job_dir: Path, required_bytes: int) -> None:
    _, _, free_bytes = shutil.disk_usage(job_dir)
    if free_bytes < required_bytes:
        raise InsufficientVariationDisk(required_bytes, free_bytes)


def _run(command: list, timeout_seconds: int, code: str) -> None:
    from .ffmpeg_engine import VariationRenderError

    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout_seconds, shell=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise VariationRenderError(code, str(exc)) from exc
    if result.returncode != 0:
        raise VariationRenderError(code, result.stderr[-4000:])


def render_static_cover_intermediate(source: Path, destination: Path, probe, seed: int, timeout_seconds: int) -> StaticCoverPlan:
    """Render static + protected base + static in a disposable workspace."""
    plan = plan_static_cover(probe, seed)
    ffmpeg = get_ffmpeg()
    encoder_options = video_encoder_options(
        select_video_encoder(gpu_enabled=gpu_acceleration_enabled()), cpu_preset="slow",
    )
    width = probe.width - (probe.width % 2)
    height = probe.height - (probe.height % 2)
    fps = probe.fps if probe.fps > 0 else 30.0
    command_timeout = max(30, timeout_seconds)

    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="hv2-cover-", dir=str(destination.parent)) as temp_dir:
        temp = Path(temp_dir)
        frame = temp / "cover.jpg"
        static_segment = temp / "static.mp4"
        normalized_base = temp / "base.mp4"

        crop = (
            f"crop=iw*0.6:ih*0.6:iw*{plan.crop_x_ratio:.8f}:ih*{plan.crop_y_ratio:.8f},"
            f"scale={width}:{height}"
        )
        _run([
            ffmpeg, "-v", "error", "-ss", f"{plan.timestamp:.6f}", "-i", str(source),
            "-frames:v", "1", "-vf", crop, "-q:v", "2", "-y", str(frame),
        ], command_timeout, "static_cover_frame_failed")

        _run([
            ffmpeg, "-v", "error", "-loop", "1", "-i", str(frame),
            "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
            "-t", str(plan.duration_seconds), "-r", f"{fps:.6f}",
            "-vf", f"scale={width}:{height}", *encoder_options,
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
            "-shortest", "-movflags", "+faststart", "-y", str(static_segment),
        ], command_timeout, "static_cover_segment_failed")

        normalize = [ffmpeg, "-v", "error", "-i", str(source)]
        if probe.has_audio:
            normalize += [
                "-map", "0:v:0", "-map", "0:a:0", "-vf", f"scale={width}:{height},fps={fps:.6f}",
                *encoder_options, "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-ar", "44100", "-ac", "2",
            ]
        else:
            normalize += [
                "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
                "-map", "0:v:0", "-map", "1:a:0", "-vf", f"scale={width}:{height},fps={fps:.6f}",
                *encoder_options, "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-t", f"{probe.duration:.6f}", "-shortest",
            ]
        normalize += ["-movflags", "+faststart", "-y", str(normalized_base)]
        _run(normalize, command_timeout, "static_cover_base_failed")

        _run([
            ffmpeg, "-v", "error", "-i", str(static_segment), "-i", str(normalized_base),
            "-i", str(static_segment), "-filter_complex",
            "[0:v][0:a][1:v][1:a][2:v][2:a]concat=n=3:v=1:a=1[v][a]",
            "-map", "[v]", "-map", "[a]", *encoder_options,
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart", "-y", str(destination),
        ], command_timeout, "static_cover_concat_failed")
    return plan
