"""HV7 command and failure contracts, independent of installed media tools."""

import importlib
import importlib.util
from pathlib import Path

import pytest

from backend.core.audio_media_io import _parse_ffmpeg_probe_report


def _finalizer():
    name = "backend.audio.hide_audio_51"
    assert importlib.util.find_spec(name) is not None, "HV7 5.1 finalizer is missing"
    return importlib.import_module(name)


@pytest.mark.parametrize(("gain_mode", "gain_db"), [("original", 0), ("attenuated", -18)])
def test_command_preserves_front_channels_and_places_filtered_mp3_in_lfe(gain_mode, gain_db):
    command = _finalizer().build_hide_audio_command(
        Path("video with spaces.mp4"), Path("owned audio.mp3"), Path("out.mp4"),
        gain_mode=gain_mode, duration=3.0, has_source_audio=True,
    )
    graph = command[command.index("-filter_complex") + 1]
    assert "[0:a:0]" in graph
    assert "channelsplit=channel_layout=stereo[fl][fr]" in graph
    assert "[1:a:0]" in graph
    assert "lowpass=f=120" in graph
    assert f"volume={gain_db}dB" in graph
    assert "alimiter=limit=0.95:level=false" in graph
    assert "0.0-FL|1.0-FR|2.0-FC|3.0-LFE|4.0-SL|5.0-SR" in graph
    assert "pan=5.1|FL=FL|FR=FR|FC=FC|LFE=LFE|BL=SL|BR=SR" in graph
    assert "-stream_loop" in command
    assert command[command.index("-stream_loop") + 1] == "-1"
    assert "apad" in graph and "atrim=duration=3.000000" in graph
    assert command[command.index("-c:v") + 1] == "copy"
    assert command[command.index("-c:a") + 1] == "aac"
    assert command[command.index("-ar") + 1] == "48000"
    assert command[command.index("-ac") + 1] == "6"
    assert command[command.index("-t") + 1] == "3.000000"
    assert command[command.index("-i") + 1] == "video with spaces.mp4"
    assert command[-1] == "out.mp4"
    assert "-shortest" not in command


@pytest.mark.parametrize("gain_db", [-48, -18, -7, 0])
def test_command_accepts_continuous_bounded_lfe_gain(gain_db):
    command = _finalizer().build_hide_audio_command(
        Path("video.mp4"), Path("audio.mp3"), Path("out.mp4"),
        gain_db=gain_db, duration=3.0, has_source_audio=True,
    )
    graph = command[command.index("-filter_complex") + 1]
    assert f"volume={gain_db}dB" in graph


@pytest.mark.parametrize("gain_db", [-49, 1, float("nan"), float("inf")])
def test_command_rejects_out_of_range_or_non_finite_lfe_gain(gain_db):
    with pytest.raises(ValueError, match="unsupported_hv7_gain_db"):
        _finalizer().build_hide_audio_command(
            Path("video.mp4"), Path("audio.mp3"), Path("out.mp4"),
            gain_db=gain_db, duration=3.0, has_source_audio=True,
        )


def test_command_supplies_stereo_silence_for_video_without_audio():
    command = _finalizer().build_hide_audio_command(
        Path("silent.mp4"), Path("audio.mp3"), Path("out.mp4"),
        duration=1, has_source_audio=False,
    )
    graph = command[command.index("-filter_complex") + 1]
    assert "[0:a:0]" not in graph
    assert "anullsrc=channel_layout=stereo:sample_rate=48000" in graph
    assert "[silence]asplit=3[fc][sl][sr]" in graph


@pytest.mark.parametrize("duration", [0, -1, float("nan"), float("inf")])
def test_command_rejects_non_positive_or_non_finite_video_duration(duration):
    with pytest.raises(ValueError, match="video_duration_missing"):
        _finalizer().build_hide_audio_command(
            Path("source.mp4"), Path("audio.mp3"), Path("out.mp4"),
            duration=duration, has_source_audio=True,
        )


def test_command_rejects_unknown_gain_instead_of_using_original():
    with pytest.raises(ValueError, match="unsupported_hv7_gain_mode"):
        _finalizer().build_hide_audio_command(
            Path("source.mp4"), Path("audio.mp3"), Path("out.mp4"),
            gain_mode="loud", duration=1, has_source_audio=True,
        )


@pytest.mark.parametrize("layout", ["5.1", "5.1(side)"])
def test_ffmpeg_fallback_retains_six_channel_layout(layout):
    facts = _parse_ffmpeg_probe_report(
        "Input #0, mov, from 'source.mp4':\n"
        "  Duration: 00:00:01.20, start: 0.000000, bitrate: 50 kb/s\n"
        f"  Stream #0:0(und): Audio: aac (LC), 48000 Hz, {layout}, fltp\n"
        "Output #0, null, to 'pipe:':\n"
        "  Stream #0:0(und): Audio: pcm_s16le, 48000 Hz, stereo, s16\n"
    )
    assert facts["streams"] == [{
        "codec_type": "audio", "codec_name": "aac", "sample_rate": "48000",
        "channels": 6, "channel_layout": layout,
    }]


def test_failed_encode_preserves_existing_output_and_cleans_temporary(tmp_path, monkeypatch):
    finalizer = _finalizer()
    output = tmp_path / "result.mp4"
    output.write_bytes(b"existing validated result")
    monkeypatch.setattr(finalizer, "probe_media", lambda _: {
        "streams": [{"codec_type": "video", "duration": "1"}], "format": {},
    })

    def fail(command, **_kwargs):
        Path(command[-1]).write_bytes(b"partial encode")
        raise RuntimeError("ffmpeg_audio_processing_failed")

    monkeypatch.setattr(finalizer, "run_ffmpeg", fail)
    with pytest.raises(RuntimeError, match="ffmpeg_audio_processing_failed"):
        finalizer.apply_hide_audio_51(tmp_path / "source.mp4", tmp_path / "audio.mp3", output)
    assert output.read_bytes() == b"existing validated result"
    assert list(tmp_path.iterdir()) == [output]


def test_ffmpeg_fallback_reads_mp4_stream_ids():
    facts = _parse_ffmpeg_probe_report(
        "Input #0, mov, from 'source.mp4':\n"
        "  Duration: 00:00:01.20, start: 0.000000, bitrate: 50 kb/s\n"
        "  Stream #0:0[0x1](und): Video: mpeg4, yuv420p, 64x64, 10 fps\n"
        "  Stream #0:1[0x2](und): Audio: aac (LC), 48000 Hz, 5.1, fltp\n"
    )
    assert [s["codec_type"] for s in facts["streams"]] == ["video", "audio"]
    assert facts["streams"][1]["channel_layout"] == "5.1"
