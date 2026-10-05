from unittest.mock import patch
import subprocess

import pytest

from backend.core.ffmpeg_path import get_ffmpeg
from backend.video_variations.ffmpeg_engine import MediaProbe, probe_media, render_edit_intermediate
from backend.video_variations.static_cover import (
    InsufficientVariationDisk,
    StaticCoverPlan,
    ensure_disk_capacity,
    plan_static_cover,
)


def test_static_cover_plan_is_seeded_bounded_and_uses_allowed_duration():
    probe = MediaProbe(1080, 1920, 30.0, 100.0, True)
    plan = plan_static_cover(probe, seed=44)
    assert plan == plan_static_cover(probe, seed=44)
    assert 10.0 <= plan.timestamp <= 90.0
    assert 0 <= plan.crop_x_ratio <= 0.4
    assert 0 <= plan.crop_y_ratio <= 0.4
    assert plan.duration_seconds in {600, 900, 1500}


def test_twenty_five_minute_plan_fails_before_render_when_disk_is_short(tmp_path):
    with patch("shutil.disk_usage", return_value=(10_000, 9_500, 500)):
        with pytest.raises(InsufficientVariationDisk):
            ensure_disk_capacity(tmp_path, required_bytes=501)


def test_static_cover_renders_static_base_static_with_aac(tmp_path):
    source = tmp_path / "source.mp4"
    destination = tmp_path / "cover.mp4"
    subprocess.run([
        get_ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
        "testsrc2=size=160x120:rate=12", "-f", "lavfi", "-i",
        "sine=frequency=440:sample_rate=44100", "-t", "1", "-c:v", "libx264",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-y", str(source),
    ], check=True, capture_output=True, text=True)
    short_plan = StaticCoverPlan(0.5, 0.1, 0.2, 1)

    with patch("backend.video_variations.static_cover.plan_static_cover", return_value=short_plan):
        render_edit_intermediate("capa_estatica", source, destination, seed=44, timeout_seconds=120)

    probe = probe_media(destination)
    assert probe.duration == pytest.approx(3.0, abs=0.35)
    assert (probe.width, probe.height) == (160, 120)
    assert probe.has_audio
    decoded = subprocess.run([
        get_ffmpeg(), "-v", "error", "-i", str(destination), "-f", "null", "-",
    ], capture_output=True, text=True)
    assert decoded.returncode == 0, decoded.stderr
