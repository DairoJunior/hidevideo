"""Legacy H.264 delivery must not publish copied MPEG-4 as libx264 output."""

import subprocess

import pytest

from backend.core import video_io


@pytest.mark.parametrize("with_audio", [False, True])
@pytest.mark.parametrize("failure", ["timeout", "missing_ffmpeg", "nonzero", "missing_output", "empty_output"])
def test_h264_delivery_raises_instead_of_returning_unencoded_video(monkeypatch, tmp_path, with_audio, failure):
    source = tmp_path / "opencv-mp4v.mp4"
    output = tmp_path / "delivery.mp4"
    source.write_bytes(b"mpeg4 part 2")
    monkeypatch.setattr(video_io, "get_ffmpeg", lambda: "ffmpeg")

    def run(command, **_kwargs):
        if failure == "timeout":
            raise subprocess.TimeoutExpired(command, 300)
        if failure == "missing_ffmpeg":
            raise FileNotFoundError("ffmpeg unavailable")
        if failure == "nonzero":
            output.write_bytes(b"incomplete")
            return subprocess.CompletedProcess(command, 1, stdout="", stderr="encode failed")
        if failure == "empty_output":
            output.touch()
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(video_io.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="H.264"):
        if with_audio:
            video_io.mux_audio_video(str(source), str(tmp_path / "audio.wav"), str(output))
        else:
            video_io.reencode_to_h264(str(source), str(output))
    assert source.read_bytes() == b"mpeg4 part 2"
    assert not output.exists() or output.read_bytes() != source.read_bytes()


@pytest.mark.parametrize("with_audio", [False, True])
def test_h264_delivery_returns_only_successful_nonempty_libx264_output(monkeypatch, tmp_path, with_audio):
    source = tmp_path / "opencv-mp4v.mp4"
    output = tmp_path / "delivery.mp4"
    source.write_bytes(b"mpeg4 part 2")
    monkeypatch.setattr(video_io, "get_ffmpeg", lambda: "ffmpeg")

    def run(command, **_kwargs):
        assert command[command.index("-c:v") + 1] == "libx264"
        output.write_bytes(b"h264")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(video_io.subprocess, "run", run)
    if with_audio:
        result = video_io.mux_audio_video(str(source), str(tmp_path / "audio.wav"), str(output))
    else:
        result = video_io.reencode_to_h264(str(source), str(output))
    assert result == str(output)
    assert output.read_bytes() == b"h264"
