from pathlib import Path
import subprocess

import pytest

from backend.core.ffmpeg_path import get_ffmpeg
from backend.video_variations.ffmpeg_engine import probe_media, render_edit_intermediate


@pytest.fixture(scope="module")
def media_sources(tmp_path_factory):
    root = tmp_path_factory.mktemp("variation-media")
    ffmpeg = get_ffmpeg()
    with_audio = root / "with-audio.mp4"
    silent = root / "silent.mp4"
    subprocess.run([
        ffmpeg, "-v", "error", "-f", "lavfi", "-i",
        "testsrc2=size=160x120:rate=12", "-f", "lavfi", "-i",
        "sine=frequency=440:sample_rate=44100", "-t", "2", "-c:v", "libx264",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-y", str(with_audio),
    ], check=True, capture_output=True, text=True)
    subprocess.run([
        ffmpeg, "-v", "error", "-f", "lavfi", "-i",
        "testsrc2=size=160x120:rate=12", "-t", "2", "-c:v", "libx264",
        "-pix_fmt", "yuv420p", "-an", "-y", str(silent),
    ], check=True, capture_output=True, text=True)
    return with_audio, silent


@pytest.mark.parametrize("profile_id", [
    "sutil_clean", "warm_crop", "reframe_lateral", "foco_central", "blur_entrada",
])
@pytest.mark.parametrize("source_index", [0, 1])
def test_standard_profiles_render_decodable_audio_aware_media(media_sources, tmp_path, profile_id, source_index):
    source = media_sources[source_index]
    destination = tmp_path / f"{profile_id}.mp4"

    result = render_edit_intermediate(profile_id, source, destination, seed=41, timeout_seconds=120)

    decoded = subprocess.run([
        get_ffmpeg(), "-v", "error", "-i", str(destination), "-f", "null", "-",
    ], capture_output=True, text=True)
    assert decoded.returncode == 0, decoded.stderr
    probe = probe_media(Path(result["output_path"]))
    assert probe.width % 2 == 0
    assert probe.height % 2 == 0
    assert probe.has_audio is (source_index == 0)
