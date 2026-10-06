"""Construct and validate the HV7 Hide Audio AAC 5.1 delivery track."""

from pathlib import Path

from backend.core.audio_media_io import probe_media, run_ffmpeg
from backend.core.ffmpeg_path import get_ffmpeg


GAIN_DB = {"original": 0, "attenuated": -18}


def _duration_seconds(facts: dict) -> float:
    value = facts.get("format", {}).get("duration")
    if value:
        return float(value)
    video = next(
        (item for item in facts.get("streams", []) if item.get("codec_type") == "video"),
        {},
    )
    duration = float(video.get("duration") or 0)
    if duration <= 0:
        raise ValueError("video_duration_missing")
    return duration


def probe_has_audio(path: Path) -> bool:
    return any(
        item.get("codec_type") == "audio"
        for item in probe_media(Path(path)).get("streams", [])
    )


def build_hide_audio_command(
    video_path: Path,
    mp3_path: Path,
    destination: Path,
    gain_mode: str,
    *,
    source_has_audio: bool,
    duration_seconds: float,
) -> list[str]:
    if gain_mode not in GAIN_DB:
        raise ValueError("unsupported_hv7_gain_mode")
    duration = float(duration_seconds)
    if duration <= 0:
        raise ValueError("video_duration_missing")
    exact = f"{duration:.6f}"
    gain_db = GAIN_DB[gain_mode]
    source = (
        f"[0:a:0]aresample=48000,aformat=channel_layouts=stereo,"
        f"apad,atrim=duration={exact},asetpts=N/SR/TB[src]"
        if source_has_audio
        else (
            "anullsrc=channel_layout=stereo:sample_rate=48000,"
            f"atrim=duration={exact},asetpts=N/SR/TB[src]"
        )
    )
    graph = ";".join([
        source,
        "[src]channelsplit=channel_layout=stereo[fl][fr]",
        (
            f"[1:a:0]aresample=48000,aformat=channel_layouts=mono,"
            f"volume={gain_db}dB,lowpass=f=120,"
            f"aloop=loop=-1:size=2147483647,atrim=duration={exact},"
            "asetpts=N/SR/TB,alimiter=limit=0.95[lfe]"
        ),
        (
            "anullsrc=channel_layout=mono:sample_rate=48000,"
            f"atrim=duration={exact}[silence]"
        ),
        "[silence]asplit=3[fc][sl][sr]",
        (
            "[fl][fr][fc][lfe][sl][sr]"
            "join=inputs=6:channel_layout=5.1(side):"
            "map=0.0-FL|1.0-FR|2.0-FC|3.0-LFE|4.0-SL|5.0-SR[joined]"
        ),
        (
            "[joined]pan=5.1(side)|FL=FL|FR=FR|FC=FC|"
            "LFE=LFE|SL=SL|SR=SR[out]"
        ),
    ])
    return [
        get_ffmpeg(), "-v", "error",
        "-i", str(video_path),
        "-i", str(mp3_path),
        "-filter_complex", graph,
        "-map", "0:v:0",
        "-map", "[out]",
        "-c:v", "copy",
        "-c:a", "aac",
        "-ar", "48000",
        "-ac", "6",
        "-t", exact,
        "-movflags", "+faststart",
        "-y", str(destination),
    ]


def validate_hide_audio_51(video_path: Path, output_path: Path) -> dict:
    output = Path(output_path)
    if not output.is_file() or output.stat().st_size <= 0:
        raise ValueError("output_validation_failed")
    source_facts = probe_media(Path(video_path))
    output_facts = probe_media(output)
    videos = [
        item for item in output_facts.get("streams", [])
        if item.get("codec_type") == "video"
    ]
    audio = [
        item for item in output_facts.get("streams", [])
        if item.get("codec_type") == "audio"
    ]
    if len(videos) != 1:
        raise ValueError("output_video_missing")
    if len(audio) != 1:
        raise ValueError("output_audio_stream_count_invalid")
    stream = audio[0]
    if stream.get("codec_name") != "aac" or int(stream.get("channels") or 0) != 6:
        raise ValueError("output_audio_layout_invalid")
    layout = str(stream.get("channel_layout") or "")
    if layout not in {"5.1", "5.1(side)"}:
        raise ValueError("output_audio_layout_invalid")
    source_duration = _duration_seconds(source_facts)
    output_duration = _duration_seconds(output_facts)
    if abs(output_duration - source_duration) > 0.1:
        raise ValueError("output_duration_invalid")
    return {
        "decodable": True,
        "duration": output_duration,
        "audio_streams": 1,
        "codec": "aac",
        "channels": 6,
        "channel_layout": layout,
        "sample_rate": int(stream.get("sample_rate") or 48000),
        "downmix_device_dependent": True,
    }


def apply_hide_audio_51(
    video_path: Path,
    mp3_path: Path,
    destination: Path,
    gain_mode: str,
) -> dict:
    video = Path(video_path)
    mp3 = Path(mp3_path)
    output = Path(destination)
    if gain_mode not in GAIN_DB:
        raise ValueError("unsupported_hv7_gain_mode")
    facts = probe_media(video)
    duration = _duration_seconds(facts)
    has_audio = any(
        item.get("codec_type") == "audio" for item in facts.get("streams", [])
    )
    temporary = output.with_name(f".{output.name}.hide-audio.tmp.mp4")
    try:
        command = build_hide_audio_command(
            video,
            mp3,
            temporary,
            gain_mode,
            source_has_audio=has_audio,
            duration_seconds=duration,
        )
        run_ffmpeg(command, timeout_seconds=7200)
        report = validate_hide_audio_51(video, temporary)
        temporary.replace(output)
        return {
            "gain_mode": gain_mode,
            "gain_db": GAIN_DB[gain_mode],
            **report,
        }
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
