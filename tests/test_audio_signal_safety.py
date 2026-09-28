import hashlib
import struct
import wave

import numpy as np

from backend.audio.transform_registry import apply_audio_profile, resolve_audio_profile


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
