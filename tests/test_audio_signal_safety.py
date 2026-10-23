import hashlib
import struct
import wave
import subprocess

import numpy as np

from backend.audio.transform_registry import apply_audio_profile, resolve_audio_profile
from backend.core.audio_media_io import probe_media
from backend.core.ffmpeg_path import get_ffmpeg


def _write_stereo_fixture(path, frames=1600, sample_rate=16000):
    timeline = np.arange(frames, dtype=np.float64) / sample_rate
    left = np.sin(2 * np.pi * 440 * timeline) * 0.2
    right = np.sin(2 * np.pi * 660 * timeline) * 0.2
    interleaved = np.column_stack((left, right)).reshape(-1)
    pcm = (interleaved * 32767).astype("<i2").tobytes()
    with wave.open(str(path), "wb") as target:
        target.setnchannels(2)
        target.setsampwidth(2)
        target.setframerate(sample_rate)
        target.writeframes(pcm)


def _wav_info(path):
    with wave.open(str(path), "rb") as source:
        raw = source.readframes(source.getnframes())
        return {
            "channels": source.getnchannels(),
            "frames": source.getnframes(),
            "samples": np.frombuffer(raw, dtype="<i2"),
        }


def test_seed_makes_audio_output_reproducible_and_safe(tmp_path):
    source = tmp_path / "source.wav"
    first = tmp_path / "first.wav"
    second = tmp_path / "second.wav"
    _write_stereo_fixture(source)
    profile = resolve_audio_profile("balanced")

    first_report = apply_audio_profile(source, first, profile, seed=17)
    second_report = apply_audio_profile(source, second, profile, seed=17)
    first_info = _wav_info(first)
    second_info = _wav_info(second)

    assert hashlib.sha256(first.read_bytes()).digest() == hashlib.sha256(
        second.read_bytes()
    ).digest()
    assert first_info["channels"] == second_info["channels"] == 2
    assert first_info["frames"] == second_info["frames"] == 1600
    assert np.isfinite(first_info["samples"]).all()
    assert first_report["cpu_only"] is True
    assert first_report["seed"] == second_report["seed"] == 17
    assert first_report["status"] == "applied"
    assert first_report["changed_sample_ratio"] > 0
    assert 0.95 <= first_report["rms_ratio"] <= 1.05
    assert first_report["output_peak"] <= 0.98


def test_probe_media_uses_ffmpeg_when_ffprobe_is_unavailable(tmp_path, monkeypatch):
    source = tmp_path / "source.wav"
    subprocess.run(
        [get_ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
         "sine=frequency=440:duration=0.5", "-c:a", "pcm_s16le", "-y", str(source)],
        check=True,
        capture_output=True,
    )
    monkeypatch.setattr("backend.core.audio_media_io.get_ffprobe", lambda: "")

    facts = probe_media(source)

    assert float(facts["format"]["duration"]) == 0.5
    assert facts["streams"][0]["codec_type"] == "audio"
    assert facts["streams"][0]["channels"] == 1
