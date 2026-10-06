import importlib
import subprocess
from pathlib import Path

import pytest

from backend.core.audio_media_io import probe_media
from backend.core.ffmpeg_path import get_ffmpeg


def engine():
    return importlib.import_module("backend.audio.hide_audio_51")


def make_video(path: Path, *, with_audio: bool) -> None:
    command = [
        get_ffmpeg(), "-v", "error",
        "-f", "lavfi", "-i", "color=c=blue:s=64x64:d=2:r=10",
    ]
    if with_audio:
        command += ["-f", "lavfi", "-i", "sine=frequency=440:duration=2"]
    command += ["-c:v", "mpeg4"]
    if with_audio:
        command += ["-c:a", "aac"]
    command += ["-t", "2", "-y", str(path)]
    subprocess.run(command, check=True, capture_output=True)


def make_mp3(path: Path) -> None:
    subprocess.run(
        [
            get_ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
            "sine=frequency=60:duration=0.4", "-c:a", "libmp3lame", "-y", str(path),
        ],
        check=True,
        capture_output=True,
    )


def lfe_peak(path: Path) -> int:
    completed = subprocess.run(
        [
            get_ffmpeg(), "-v", "error", "-i", str(path),
            "-map", "0:a:0", "-af", "pan=mono|c0=LFE",
            "-f", "s16le", "-acodec", "pcm_s16le", "-",
        ],
        check=True,
        capture_output=True,
    )
    samples = memoryview(completed.stdout).cast("h")
    return max((abs(sample) for sample in samples), default=0)


@pytest.mark.parametrize("gain_mode", ["original", "attenuated"])
@pytest.mark.parametrize("with_audio", [True, False])
def test_hide_audio_builds_decodable_51_with_nonzero_lfe(
    tmp_path, gain_mode, with_audio,
):
    source = tmp_path / f"source-{with_audio}.mp4"
    layer = tmp_path / "layer.mp3"
    output = tmp_path / f"result-{gain_mode}-{with_audio}.mp4"
    make_video(source, with_audio=with_audio)
    make_mp3(layer)

    report = engine().apply_hide_audio_51(source, layer, output, gain_mode)
    facts = probe_media(output)
    audio = [item for item in facts["streams"] if item.get("codec_type") == "audio"]
    video = [item for item in facts["streams"] if item.get("codec_type") == "video"]
    duration = float(facts["format"]["duration"])

    assert report["decodable"] is True
    assert report["gain_mode"] == gain_mode
    assert len(video) == 1
    assert len(audio) == 1
    assert audio[0]["codec_name"] == "aac"
    assert int(audio[0]["channels"]) == 6
    assert audio[0].get("channel_layout") in {"5.1", "5.1(side)"}
    assert abs(duration - 2.0) <= 0.1
    assert lfe_peak(output) > 0
