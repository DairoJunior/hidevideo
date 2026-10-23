from pathlib import Path
import subprocess

import pytest

from backend.core.ffmpeg_path import get_ffmpeg
from backend.video_variations import ffmpeg_engine
from backend.video_variations.ffmpeg_engine import MediaProbe, build_edit_command


PROBE_WITH_AUDIO = MediaProbe(1080, 1920, 30.0, 30.0, True)


@pytest.mark.parametrize("encoder", ["h264_nvenc", "libx264"])
def test_gpu_variation_command_and_report_use_actual_selected_encoder(monkeypatch, tmp_path, encoder):
    from backend.core import ffmpeg_encoder

    monkeypatch.setenv("HIDEVIDEO_GPU_ACCELERATION", "1")
    monkeypatch.setattr(ffmpeg_encoder, "_probe_default", lambda: encoder)
    monkeypatch.setattr(ffmpeg_engine, "probe_media", lambda path: PROBE_WITH_AUDIO)
    destination = tmp_path / "out.mp4"
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        destination.write_bytes(b"encoded-video")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(ffmpeg_engine.subprocess, "run", run)
    result = ffmpeg_engine.render_edit_intermediate(
        "warm_crop", tmp_path / "in.mp4", destination, seed=9, timeout_seconds=30,
    )
    command = commands[0]
    assert command[command.index("-c:v") + 1] == encoder
    assert command[command.index("-c:a") + 1] == "aac"
    assert result["video_encoder"] == encoder
    assert result["gpu_acceleration_used"] is (encoder == "h264_nvenc")
    assert result["video_encoder_fallback"] is (encoder == "libx264")
    if encoder == "h264_nvenc":
        assert "-crf" not in command
        assert command[command.index("-cq") + 1] == "18"
    else:
        assert command[command.index("-preset") + 1] == "slow"
        assert command[command.index("-crf") + 1] == "18"


@pytest.mark.parametrize(("profile_id", "token"), [
    ("sutil_clean", "hflip"),
    ("warm_crop", "colorbalance"),
    ("cool_cinematic", "noise="),
    ("vibrant_boost", "rotate="),
    ("muted_fade", "fade=t=out"),
    ("zoom_quente", "crop="),
    ("cinza_suave", "vignette="),
    ("reframe_lateral", "overlay="),
    ("sepia_leve", "hue=h=10"),
    ("neon_pop", "unsharp="),
    ("foco_central", "gblur="),
    ("gelo", "hue=h=-15"),
    ("dark_moody", "eq=brightness=-0.15"),
    ("retro_vhs", "noise="),
    ("limpo_pro", "hqdn3d="),
    ("blur_entrada", "enable='lte(t,5)'"),
])
def test_each_standard_profile_builds_its_required_filter(profile_id, token):
    command = build_edit_command(profile_id, Path("in.mp4"), Path("out.mp4"), PROBE_WITH_AUDIO, 9)
    assert token in " ".join(command)
    assert command[-1] == "out.mp4"
    assert "libx264" in command and "yuv420p" in command and "+faststart" in command


def test_silent_input_omits_audio_map_and_audio_filter():
    silent = MediaProbe(640, 360, 24.0, 5.0, False)
    command = build_edit_command("sutil_clean", Path("in.mp4"), Path("out.mp4"), silent, 9)
    joined = " ".join(command)
    assert "[0:a]" not in joined
    assert "0:a?" not in joined
    assert "atempo" not in joined


def test_slow_video_profiles_slow_audio_to_match_the_video_timeline():
    command = build_edit_command("warm_crop", Path("in.mp4"), Path("out.mp4"), PROBE_WITH_AUDIO, 9)
    joined = " ".join(command)
    assert "setpts=PTS/0.9" in joined
    assert "[0:a]atempo=0.9[a]" in joined
    assert "-c:a aac" in joined
    assert "-shortest" not in joined


def test_manifest_seed_is_normalized_to_ffmpeg_noise_range():
    manifest_seed = 6_831_454_145_019_129_197
    command = build_edit_command(
        "gelo", Path("in.mp4"), Path("out.mp4"), PROBE_WITH_AUDIO, manifest_seed,
    )
    joined = " ".join(command)

    assert f"all_seed={manifest_seed % 2_147_483_647}" in joined
    assert f"all_seed={manifest_seed}" not in joined


def test_media_probe_uses_ffmpeg_when_ffprobe_is_unavailable(tmp_path, monkeypatch):
    source = tmp_path / "source.mp4"
    subprocess.run(
        [
            get_ffmpeg(), "-v", "error", "-f", "lavfi", "-i",
            "testsrc2=size=96x64:rate=8", "-t", "0.75", "-c:v", "libx264",
            "-pix_fmt", "yuv420p", "-an", "-y", str(source),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    monkeypatch.setattr(ffmpeg_engine, "get_ffprobe", lambda: "")

    probe = ffmpeg_engine.probe_media(source)

    assert (probe.width, probe.height) == (96, 64)
    assert probe.fps == pytest.approx(8.0)
    assert probe.duration == pytest.approx(0.75, abs=0.02)
    assert probe.has_audio is False
