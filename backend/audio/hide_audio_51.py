"""Atomically deliver HV7 video with its soundtrack and an MP3 LFE layer."""

from __future__ import annotations

import math
import re
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile

from backend.core.audio_media_io import probe_media, run_ffmpeg
from backend.core.ffmpeg_path import get_ffmpeg


GAIN_DB = {"original": 0, "attenuated": -18}


def normalize_lfe_gain_db(gain_db=None, gain_mode: str = "attenuated") -> float:
    if gain_db is None:
        if gain_mode not in GAIN_DB:
            raise ValueError("unsupported_hv7_gain_mode")
        gain_db = GAIN_DB[gain_mode]
    try:
        value = float(gain_db)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("unsupported_hv7_gain_db") from exc
    if not math.isfinite(value) or value < -48 or value > 0:
        raise ValueError("unsupported_hv7_gain_db")
    return value


def _positive_duration(value) -> float:
    duration = float(value or 0)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("video_duration_missing")
    return duration


def _video_duration(facts: dict) -> float:
    video = next((s for s in facts.get("streams", []) if s.get("codec_type") == "video"), None)
    if video is None:
        raise ValueError("video_stream_missing")
    # A soundtrack can extend beyond the picture. The picture owns duration.
    return _positive_duration(video.get("duration") or facts.get("format", {}).get("duration"))


def _decoded_audio_duration(path: Path) -> float:
    """Count decoded samples when the FFprobe-free report lacks stream duration."""
    result = subprocess.run([
        get_ffmpeg(), "-v", "error", "-xerror", "-nostats", "-progress", "pipe:1",
        "-i", str(path), "-map", "0:a:0", "-af", "asetpts=N/SR/TB", "-f", "null", "-",
    ], capture_output=True, text=True, timeout=7200)
    if result.returncode != 0:
        raise RuntimeError("ffmpeg_audio_processing_failed")
    times = re.findall(r"^out_time_us=(\d+)$", result.stdout, re.MULTILINE)
    return _positive_duration(int(times[-1]) / 1_000_000 if times else 0)


def build_hide_audio_command(
    source: Path,
    mp3_path: Path,
    output_path: Path,
    *,
    duration: float,
    has_source_audio: bool,
    gain_mode: str = "attenuated",
    gain_db=None,
) -> list[str]:
    """Build a bounded-memory 5.1 mux; gain must already be role-normalized."""
    resolved_gain_db = normalize_lfe_gain_db(gain_db, gain_mode)
    exact = f"{_positive_duration(duration):.6f}"
    front = (
        # Materialize timestamp gaps (including a delayed audio start) before
        # resetting timestamps. Otherwise source samples shift ahead of video.
        "[0:a:0]aresample=48000:async=1:first_pts=0,aformat=channel_layouts=stereo,apad,"
        if has_source_audio else "anullsrc=channel_layout=stereo:sample_rate=48000,"
    ) + f"atrim=duration={exact},asetpts=N/SR/TB[src]"
    graph = ";".join([
        front,
        "[src]channelsplit=channel_layout=stereo[fl][fr]",
        "[1:a:0]aresample=48000,aformat=channel_layouts=mono,"
        f"lowpass=f=120,volume={resolved_gain_db:g}dB,"
        # MP3 loop timestamps include repeated encoder-delay gaps. Reset from
        # decoded samples before trimming, or longer loops lose LFE duration.
        f"asetpts=N/SR/TB,atrim=duration={exact},"
        "alimiter=limit=0.95:level=false:latency=true[lfe]",
        "anullsrc=channel_layout=mono:sample_rate=48000,"
        f"atrim=duration={exact},asetpts=N/SR/TB[silence]",
        "[silence]asplit=3[fc][sl][sr]",
        "[fl][fr][fc][lfe][sl][sr]join=inputs=6:channel_layout=5.1(side):"
        "map=0.0-FL|1.0-FR|2.0-FC|3.0-LFE|4.0-SL|5.0-SR[joined]",
        # AAC's native 5.1 uses back surrounds; both surround pairs are silent.
        "[joined]pan=5.1|FL=FL|FR=FR|FC=FC|LFE=LFE|BL=SL|BR=SR[out]",
    ])
    return [
        get_ffmpeg(), "-v", "error", "-i", str(source),
        "-stream_loop", "-1", "-i", str(mp3_path),
        "-filter_complex", graph, "-map", "0:v:0", "-map", "[out]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "384k",
        "-ar", "48000", "-ac", "6", "-t", exact,
        "-movflags", "+faststart", "-y", str(output_path),
    ]


def validate_hide_audio_51(source: Path, output_path: Path) -> dict:
    """Check the delivery contract and decode both streams before publication."""
    output = Path(output_path)
    if not output.is_file() or output.stat().st_size <= 0:
        raise ValueError("output_validation_failed")
    source_duration = _video_duration(probe_media(Path(source)))
    facts = probe_media(output)
    videos = [s for s in facts.get("streams", []) if s.get("codec_type") == "video"]
    audio = [s for s in facts.get("streams", []) if s.get("codec_type") == "audio"]
    if len(videos) != 1:
        raise ValueError("output_video_missing")
    if len(audio) != 1:
        raise ValueError("output_audio_stream_count_invalid")
    stream = audio[0]
    if (
        stream.get("codec_name") != "aac"
        or int(stream.get("channels") or 0) != 6
        or stream.get("channel_layout") not in {"5.1", "5.1(side)"}
        or int(stream.get("sample_rate") or 0) != 48000
    ):
        raise ValueError("output_audio_layout_invalid")
    duration = _positive_duration(facts.get("format", {}).get("duration") or videos[0].get("duration"))
    picture_duration = _video_duration(facts)
    audio_duration = (
        _positive_duration(stream["duration"])
        if stream.get("duration") else _decoded_audio_duration(output)
    )
    if any(abs(value - source_duration) > 0.1 for value in (duration, picture_duration, audio_duration)):
        raise ValueError("output_duration_invalid")
    run_ffmpeg([
        get_ffmpeg(), "-v", "error", "-xerror", "-i", str(output),
        "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-",
    ], timeout_seconds=7200)
    return {
        "duration": duration, "audio_streams": 1, "codec": "aac", "channels": 6,
        "channel_layout": stream["channel_layout"], "sample_rate": 48000,
        "decodable": True, "downmix_device_dependent": True,
    }


def apply_hide_audio_51(
    source: Path,
    mp3_path: Path,
    output_path: Path,
    *,
    gain_mode: str = "attenuated",
    gain_db=None,
) -> dict:
    """Encode and validate a sibling temporary, then atomically replace output."""
    resolved_gain_db = normalize_lfe_gain_db(gain_db, gain_mode)
    source = Path(source)
    output = Path(output_path)
    facts = probe_media(source)
    duration = _video_duration(facts)
    has_audio = any(s.get("codec_type") == "audio" for s in facts.get("streams", []))
    with NamedTemporaryFile(prefix=f".{output.stem}.", suffix=".hide-audio.mp4", dir=output.parent, delete=False) as handle:
        temporary = Path(handle.name)
    try:
        run_ffmpeg(build_hide_audio_command(
            source, Path(mp3_path), temporary,
            duration=duration, has_source_audio=has_audio,
            gain_mode=gain_mode, gain_db=resolved_gain_db,
        ), timeout_seconds=7200)
        report = validate_hide_audio_51(source, temporary)
        temporary.replace(output)
        resolved_mode = (
            "original" if resolved_gain_db == 0
            else "attenuated" if resolved_gain_db == -18
            else "custom"
        )
        return {"gain_mode": resolved_mode, "gain_db": resolved_gain_db, **report}
    finally:
        temporary.unlink(missing_ok=True)
