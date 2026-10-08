"""File-bounded FFmpeg helpers for the CPU audio laboratory."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

from backend.core.ffmpeg_path import get_ffmpeg, get_ffprobe


AB_LAYOUTS = {"dual_track", "stereo_split", "discrete_4ch"}


def run_ffmpeg(command, *, timeout_seconds: int = 600) -> None:
    """Execute an argument array without a shell, rejecting processing failures."""
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout_seconds)
    if result.returncode != 0:
        raise RuntimeError("ffmpeg_audio_processing_failed")


def _run_ffmpeg(command) -> None:
    run_ffmpeg(command)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def probe_media(path: Path) -> dict:
    ffprobe = get_ffprobe()
    if ffprobe:
        result = subprocess.run(
            [
                ffprobe,
                "-v", "error",
                "-show_streams",
                "-show_format",
                "-of", "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode == 0:
            return json.loads(result.stdout)

    # imageio-ffmpeg bundles ffmpeg but not ffprobe. Keep the local CPU
    # runtime functional by extracting the small set of facts this module
    # needs from ffmpeg's stable human-readable input report.
    result = subprocess.run(
        [get_ffmpeg(), "-hide_banner", "-nostats", "-progress", "pipe:1",
         "-i", str(path), "-map", "0:v:0?", "-an", "-f", "null", "-"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode != 0 and "Input #" not in result.stderr:
        raise ValueError("media_probe_failed")
    facts = _parse_ffmpeg_probe_report(result.stderr)
    # In the FFprobe-free runtime, video-only progress supplies picture
    # duration instead of mistaking a longer soundtrack for video duration.
    times = re.findall(r"^out_time_us=(\d+)$", result.stdout, re.MULTILINE)
    if result.returncode == 0 and times and int(times[-1]) > 0:
        video = next((s for s in facts["streams"] if s["codec_type"] == "video"), None)
        if video is not None:
            video["duration"] = str(int(times[-1]) / 1_000_000)
    return facts


def _parse_ffmpeg_probe_report(report: str) -> dict:
    # The fallback command also prints its decoded output; only inspect input.
    report = report.split("Output #", 1)[0]
    duration_match = re.search(
        r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", report
    )
    if not duration_match:
        raise ValueError("media_probe_failed")
    hours, minutes, seconds = duration_match.groups()
    duration = int(hours) * 3600 + int(minutes) * 60 + float(seconds)

    streams = []
    for line in report.splitlines():
        match = re.search(r"Stream #\d+:\d+(?:\[[^]]*\])?(?:\([^)]*\))?:\s+(Audio|Video):\s*([^,\s]+)(.*)", line)
        if not match:
            continue
        kind, codec, details = match.groups()
        stream = {"codec_type": kind.lower(), "codec_name": codec}
        rate = re.search(r"(\d+)\s*Hz", details)
        if rate:
            stream["sample_rate"] = rate.group(1)
        channel_match = re.search(r",\s*(mono|stereo|quad|4\.0|5\.1(?:\(side\))?|7\.1)(?:,|\s|$)", details)
        if channel_match:
            channel_counts = {"mono": 1, "stereo": 2, "quad": 4, "4.0": 4, "5.1": 6, "5.1(side)": 6, "7.1": 8}
            stream["channels"] = channel_counts[channel_match.group(1)]
            stream["channel_layout"] = channel_match.group(1)
        streams.append(stream)
    if not streams:
        raise ValueError("media_probe_failed")
    return {"streams": streams, "format": {"duration": str(duration)}}


def extract_audio_pcm(source: Path, output_wav: Path) -> None:
    _run_ffmpeg([
        get_ffmpeg(), "-v", "error", "-i", str(source),
        "-map", "0:a:0", "-c:a", "pcm_s16le", "-ar", "48000",
        "-y", str(output_wav),
    ])
    if not Path(output_wav).is_file() or Path(output_wav).stat().st_size <= 44:
        raise ValueError("audio_stream_missing")


def build_ab_layout(
    reference_wav: Path,
    transformed_wav: Path,
    output_path: Path,
    layout: str,
) -> dict:
    """Encode an explicit A/B comparison; this is never a hidden-channel claim."""
    if layout not in AB_LAYOUTS:
        raise ValueError("unsupported_ab_layout")
    base = [
        get_ffmpeg(), "-v", "error",
        "-i", str(reference_wav), "-i", str(transformed_wav),
    ]
    if layout == "dual_track":
        command = base + [
            "-map", "0:a:0", "-map", "1:a:0", "-c:a", "aac",
            "-metadata:s:a:0", "title=Reference A",
            "-metadata:s:a:1", "title=Transformed B",
            "-y", str(output_path),
        ]
        streams = [
            {"index": 0, "label": "Reference A"},
            {"index": 1, "label": "Transformed B"},
        ]
        channels = None
    elif layout == "stereo_split":
        command = base + [
            "-filter_complex",
            "[0:a]pan=mono|c0=c0[a];[1:a]pan=mono|c0=c0[b];"
            "[a][b]amerge=inputs=2[out]",
            "-map", "[out]", "-ac", "2", "-c:a", "aac",
            "-metadata:s:a:0", "title=A left / B right",
            "-y", str(output_path),
        ]
        streams = [{"index": 0, "label": "Reference A left; Transformed B right"}]
        channels = 2
    else:
        command = base + [
            "-filter_complex",
            "[0:a]pan=stereo|c0=c0|c1=c0[a];"
            "[1:a]pan=stereo|c0=c0|c1=c0[b];"
            "[a][b]join=inputs=2:channel_layout=quad[out]",
            "-map", "[out]", "-ac", "4", "-c:a", "aac",
            "-metadata:s:a:0", "title=A front / B back",
            "-y", str(output_path),
        ]
        streams = [{"index": 0, "label": "Reference A front; Transformed B back"}]
        channels = 4
    _run_ffmpeg(command)
    return {
        "claim": "explicit_ab_comparison",
        "layout": layout,
        "codec": "aac",
        "channels": channels,
        "streams": streams,
        "reference_sha256": _sha256(reference_wav),
        "transformed_sha256": _sha256(transformed_wav),
        "downmix_warning": True,
    }


def mux_transformed_audio(source: Path, audio_source: Path, output_path: Path) -> None:
    facts = probe_media(source)
    has_video = any(stream.get("codec_type") == "video" for stream in facts.get("streams", []))
    command = [get_ffmpeg(), "-v", "error", "-i", str(source), "-i", str(audio_source)]
    if has_video:
        command += ["-map", "0:v:0", "-map", "1:a", "-c:v", "copy", "-c:a", "aac"]
    else:
        command += ["-map", "1:a", "-c:a", "aac"]
    command += ["-shortest", "-y", str(output_path)]
    _run_ffmpeg(command)


def validate_audio_result(source: Path, output_path: Path) -> dict:
    if not Path(output_path).is_file() or Path(output_path).stat().st_size <= 0:
        raise ValueError("output_validation_failed")
    source_facts = probe_media(source)
    output_facts = probe_media(output_path)
    audio = [s for s in output_facts.get("streams", []) if s.get("codec_type") == "audio"]
    if not audio:
        raise ValueError("output_audio_missing")
    duration = float(output_facts.get("format", {}).get("duration") or 0)
    source_duration = float(source_facts.get("format", {}).get("duration") or 0)
    if duration <= 0 or (source_duration > 0 and abs(duration - source_duration) > 1.0):
        raise ValueError("output_duration_invalid")
    return {
        "duration": duration,
        "audio_streams": len(audio),
        "channels": [int(stream.get("channels") or 0) for stream in audio],
        "codecs": [stream.get("codec_name") for stream in audio],
        "decodable": True,
    }


def validate_audio_facts(path: Path) -> dict:
    facts = probe_media(path)
    audio = [stream for stream in facts.get("streams", []) if stream.get("codec_type") == "audio"]
    if not audio:
        raise ValueError("audio_stream_missing")
    duration = float(facts.get("format", {}).get("duration") or audio[0].get("duration") or 0)
    channels = int(audio[0].get("channels") or 0)
    sample_rate = int(audio[0].get("sample_rate") or 0)
    if duration <= 0 or channels <= 0 or sample_rate <= 0:
        raise ValueError("invalid_audio_stream_metadata")
    return {
        "duration_sec": duration,
        "channels": channels,
        "sample_rate": sample_rate,
        "codec": audio[0].get("codec_name"),
        "audio_streams": len(audio),
    }
