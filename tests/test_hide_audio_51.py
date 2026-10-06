import importlib
from pathlib import Path

import pytest

from backend.core.audio_media_io import _parse_ffmpeg_probe_report


def engine():
    return importlib.import_module("backend.audio.hide_audio_51")


def test_command_maps_source_stereo_and_mp3_lfe():
    command = engine().build_hide_audio_command(
        Path("video.mp4"), Path("layer.mp3"), Path("result.mp4"),
        "attenuated", source_has_audio=True, duration_seconds=2.0,
    )

    graph = command[command.index("-filter_complex") + 1]
    assert "lowpass=f=120" in graph
    assert "volume=-18dB" in graph
    assert "FL=" in graph and "FR=" in graph and "LFE=" in graph
    assert command[command.index("-c:a") + 1] == "aac"
    assert "-shortest" not in command
    assert command[command.index("-t") + 1] == "2.000000"


def test_original_gain_uses_zero_decibels():
    command = engine().build_hide_audio_command(
        Path("video.mp4"), Path("layer.mp3"), Path("result.mp4"),
        "original", source_has_audio=True, duration_seconds=1.25,
    )
    graph = command[command.index("-filter_complex") + 1]
    assert "volume=0dB" in graph


def test_silent_source_uses_generated_stereo_silence():
    command = engine().build_hide_audio_command(
        Path("silent.mp4"), Path("layer.mp3"), Path("result.mp4"),
        "original", source_has_audio=False, duration_seconds=2.0,
    )
    assert "anullsrc=channel_layout=stereo:sample_rate=48000" in " ".join(command)


def test_unknown_gain_mode_is_rejected():
    with pytest.raises(ValueError, match="unsupported_hv7_gain_mode"):
        engine().build_hide_audio_command(
            Path("video.mp4"), Path("layer.mp3"), Path("result.mp4"),
            "boosted", source_has_audio=True, duration_seconds=2.0,
        )


def test_apply_removes_temporary_output_when_ffmpeg_fails(monkeypatch, tmp_path):
    module = engine()
    video = tmp_path / "video.mp4"
    layer = tmp_path / "layer.mp3"
    output = tmp_path / "result.mp4"
    video.write_bytes(b"video")
    layer.write_bytes(b"audio")

    monkeypatch.setattr(module, "probe_media", lambda _path: {
        "streams": [{"codec_type": "video"}, {"codec_type": "audio"}],
        "format": {"duration": "2.0"},
    })

    def fail(command, timeout_seconds):
        Path(command[-1]).write_bytes(b"partial")
        raise RuntimeError("ffmpeg_audio_processing_failed")

    monkeypatch.setattr(module, "run_ffmpeg", fail)

    with pytest.raises(RuntimeError, match="ffmpeg_audio_processing_failed"):
        module.apply_hide_audio_51(video, layer, output, "attenuated")

    assert not output.exists()
    assert not (tmp_path / ".result.mp4.hide-audio.tmp.mp4").exists()


def test_ffmpeg_probe_fallback_recognizes_51_side_layout():
    report = """
Duration: 00:00:02.00, start: 0.000000, bitrate: 400 kb/s
  Stream #0:0[0x1](und): Video: mpeg4, yuv420p, 64x64
  Stream #0:1[0x2](und): Audio: aac (LC), 48000 Hz, 5.1(side), fltp, 256 kb/s
"""

    facts = _parse_ffmpeg_probe_report(report)
    audio = [item for item in facts["streams"] if item["codec_type"] == "audio"][0]

    assert audio["channels"] == 6
    assert audio["channel_layout"] == "5.1(side)"


def test_ffmpeg_probe_fallback_ignores_transcoded_null_output_streams():
    report = """
Duration: 00:00:02.00, start: 0.000000, bitrate: 400 kb/s
  Stream #0:0[0x1](und): Video: mpeg4, yuv420p, 64x64
  Stream #0:1[0x2](und): Audio: aac (LC), 48000 Hz, 5.1, fltp
Stream mapping:
  Stream #0:0 -> #0:0 (mpeg4 (native) -> wrapped_avframe (native))
Output #0, null, to 'pipe:':
  Stream #0:0(und): Video: wrapped_avframe, yuv420p
  Stream #0:1(und): Audio: pcm_s16le, 48000 Hz, 5.1, s16
"""

    facts = _parse_ffmpeg_probe_report(report)

    assert [item["codec_name"] for item in facts["streams"]] == ["mpeg4", "aac"]
