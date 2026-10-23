import hashlib
import wave

import numpy as np
import pytest

from backend.audio.audio_perturb import AudioPerturber


def _write_fixture(path, frames=4096, sample_rate=16000):
    timeline = np.arange(frames, dtype=np.float64) / sample_rate
    signal = (
        0.28 * np.sin(2 * np.pi * 440 * timeline)
        + 0.11 * np.sin(2 * np.pi * 1300 * timeline)
    )
    pcm = (signal * 32767).astype("<i2")
    with wave.open(str(path), "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(sample_rate)
        target.writeframes(pcm.tobytes())


def _read_fixture(path):
    with wave.open(str(path), "rb") as source:
        samples = np.frombuffer(
            source.readframes(source.getnframes()), dtype="<i2"
        ).astype(np.float64) / 32768.0
        return source.getnchannels(), source.getframerate(), samples


@pytest.mark.parametrize("mode", ["phase", "quantize", "dither"])
def test_advanced_audio_mode_is_real_deterministic_and_signal_safe(tmp_path, mode):
    """Catches missing dispatches, unstable seeds, truncation, and clipping."""
    source = tmp_path / "source.wav"
    first = tmp_path / f"{mode}-first.wav"
    second = tmp_path / f"{mode}-second.wav"
    _write_fixture(source)

    first_perturber = AudioPerturber(mode=mode, intensity=0.65, seed=73)
    second_perturber = AudioPerturber(mode=mode, intensity=0.65, seed=73)
    assert first_perturber.modes == [mode]
    assert first_perturber.perturb_audio_file(str(source), str(first)) is True
    assert second_perturber.perturb_audio_file(str(source), str(second)) is True

    source_channels, source_rate, source_samples = _read_fixture(source)
    channels, sample_rate, samples = _read_fixture(first)
    assert (channels, sample_rate, len(samples)) == (
        source_channels, source_rate, len(source_samples)
    )
    assert hashlib.sha256(first.read_bytes()).digest() == hashlib.sha256(
        second.read_bytes()
    ).digest()
    assert not np.array_equal(samples, source_samples)
    assert np.isfinite(samples).all()
    assert np.max(np.abs(samples)) <= 0.98
    source_rms = np.sqrt(np.mean(source_samples ** 2))
    result_rms = np.sqrt(np.mean(samples ** 2))
    assert result_rms / source_rms == pytest.approx(1.0, abs=0.05)
    assert first_perturber.last_report["status"] == "applied"
    assert first_perturber.last_report["changed_sample_ratio"] > 0
    assert first_perturber.last_report["modes"] == [mode]


def test_complete_audio_chain_preserves_level_and_reports_each_transform(tmp_path):
    source = tmp_path / "source.wav"
    output = tmp_path / "complete.wav"
    _write_fixture(source, frames=8192, sample_rate=16000)

    perturber = AudioPerturber(mode="all", intensity=0.7, seed=19)
    assert perturber.perturb_audio_file(str(source), str(output)) is True

    _, _, original = _read_fixture(source)
    _, _, transformed = _read_fixture(output)
    assert np.sqrt(np.mean(transformed ** 2)) / np.sqrt(np.mean(original ** 2)) == pytest.approx(1.0, abs=0.05)
    assert np.max(np.abs(transformed)) <= 0.98
    assert perturber.last_report["modes"] == perturber.modes
    assert all(item["status"] == "applied" for item in perturber.last_report["transforms"])


def test_silent_input_is_explicitly_not_applied(tmp_path):
    source = tmp_path / "silence.wav"
    output = tmp_path / "output.wav"
    with wave.open(str(source), "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(16000)
        target.writeframes(np.zeros(1600, dtype="<i2").tobytes())

    perturber = AudioPerturber(mode="all", intensity=0.7, seed=5)

    assert perturber.perturb_audio_file(str(source), str(output)) is False
    assert perturber.last_report["status"] == "not_applied"
    assert perturber.last_report["reason"] == "silent_input"
    assert not output.exists()


def test_transform_failure_is_not_silently_skipped(monkeypatch, tmp_path):
    source = tmp_path / "source.wav"
    output = tmp_path / "output.wav"
    _write_fixture(source)
    perturber = AudioPerturber(mode="phase", intensity=0.7, seed=5)
    monkeypatch.setattr(
        perturber,
        "_apply_phase_randomization",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("phase exploded")),
    )

    assert perturber.perturb_audio_file(str(source), str(output)) is False
    assert perturber.last_report["status"] == "failed"
    assert perturber.last_report["reason"] == "transform_failed"
    assert "phase exploded" in perturber.last_report["error"]
    assert not output.exists()


def test_no_effect_is_not_reported_as_success(monkeypatch, tmp_path):
    source = tmp_path / "source.wav"
    output = tmp_path / "output.wav"
    _write_fixture(source)
    perturber = AudioPerturber(mode="phase", intensity=0.7, seed=5)
    monkeypatch.setattr(
        perturber, "_apply_phase_randomization", lambda audio, _rate: audio.copy(),
    )

    assert perturber.perturb_audio_file(str(source), str(output)) is False
    assert perturber.last_report["status"] == "failed"
    assert perturber.last_report["reason"] == "no_measurable_effect"
    assert not output.exists()


def test_all_audio_mode_executes_each_advanced_transform(monkeypatch):
    """Catches a new transform being registered but omitted from the full chain."""
    perturber = AudioPerturber(mode="all", seed=9)
    calls = []
    for method_name in (
        "_apply_phase_randomization",
        "_apply_non_uniform_quantization",
        "_apply_psychoacoustic_dither",
    ):
        monkeypatch.setattr(
            perturber,
            method_name,
            lambda audio, _sample_rate, name=method_name: calls.append(name) or audio,
        )

    perturber._apply_single_mode(np.ones(64), 16000, "all")

    assert calls == [
        "_apply_phase_randomization",
        "_apply_non_uniform_quantization",
        "_apply_psychoacoustic_dither",
    ]


def test_non_uniform_quantization_keeps_digital_silence_silent():
    perturber = AudioPerturber(mode="quantize", intensity=0.8, seed=5)
    silence = np.zeros(64, dtype=np.float64)

    result = perturber._apply_non_uniform_quantization(silence, 48000)

    assert np.array_equal(result, silence)


def test_psychoacoustic_dither_handles_short_audio_buffers():
    perturber = AudioPerturber(mode="dither", intensity=0.8, seed=5)
    audio = np.linspace(-0.1, 0.1, 16, dtype=np.float64)

    result = perturber._apply_psychoacoustic_dither(audio, 16000)

    assert result.shape == audio.shape
    assert np.isfinite(result).all()
    assert not np.array_equal(result, audio)
