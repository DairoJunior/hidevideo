"""Metadata cleaner: strip or spoof video metadata to avoid detection."""

import json
import logging
import subprocess
from pathlib import Path
from typing import Dict, List, Optional

from backend.core.ffmpeg_path import get_ffmpeg, get_ffprobe
from backend.core.metadata_profile import (
    COMMON_DEVICES,
    COMMON_ENCODERS,
    COMMON_LOCATIONS,
    generate_spoof_profile,
)

logger = logging.getLogger(__name__)

def strip_metadata(video_path: str, output_path: str) -> bool:
    """Strip ALL metadata from video file.

    Removes GPS, timestamps, device info, software tags, comments,
    copyright, and any other embedded metadata.

    Args:
        video_path: Input video path.
        output_path: Output video path (can be same as input).

    Returns:
        True if successful.
    """
    try:
        result = subprocess.run(
            [
                get_ffmpeg(),
                "-i", video_path,
                "-map_metadata", "-1",
                "-fflags", "+bitexact",
                "-flags:v", "+bitexact",
                "-flags:a", "+bitexact",
                "-c", "copy",
                "-y",
                output_path,
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        if result.returncode == 0:
            logger.info(f"Metadata stripped: {output_path}")
            return True
        else:
            logger.warning(f"Metadata strip failed: {result.stderr[:200]}")
            return False
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        logger.warning(f"Metadata strip error: {e}")
        return False


def spoof_metadata(
    video_path: str,
    output_path: str,
    device: Optional[Dict] = None,
    location: Optional[Dict] = None,
    profile_factory=generate_spoof_profile,
) -> bool:
    """Replace metadata with spoofed values that look organic.

    First strips all existing metadata, then injects realistic-looking
    metadata from common devices and busy cities.

    Args:
        video_path: Input video path.
        output_path: Output video path.
        device: Optional specific device dict. Random if None.
        location: Optional specific location dict. Random if None.

    Returns:
        True if successful.
    """
    profile = (
        generate_spoof_profile(device=device, location=location)
        if device is not None or location is not None
        else profile_factory()
    )
    lat = profile["latitude"]
    lon = profile["longitude"]
    date_str = profile["creation_time"]

    # Build ffmpeg metadata arguments
    metadata_args = [
        "-metadata", f"creation_time={date_str}",
        "-metadata", f"make={profile['make']}",
        "-metadata", f"model={profile['model']}",
        "-metadata", f"software={profile['software']}",
        "-metadata", f"location={lat:+.4f}{lon:+.4f}/",
        "-metadata", f"location-eng={profile['city']}",
        "-metadata", f"com.apple.quicktime.location.ISO6709={lat:+.4f}{lon:+.4f}+000.000/",
        "-metadata", "handler_name=VideoHandle",
        "-metadata", f"encoder={profile['encoder']}",
        "-metadata:s:v", f"creation_time={date_str}",
        "-metadata:s:v", "handler_name=VideoHandler",
    ]

    try:
        cmd = [
            get_ffmpeg(),
            "-i", video_path,
            "-map_metadata", "-1",
            *metadata_args,
            "-c", "copy",
            "-y",
            output_path,
        ]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if result.returncode == 0:
            logger.info(
                f"Metadata spoofed: device={profile['make']} {profile['model']}, "
                f"location={profile['city']}, date={date_str}"
            )
            return True
        else:
            logger.warning(f"Metadata spoof failed: {result.stderr[:200]}")
            return False
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        logger.warning(f"Metadata spoof error: {e}")
        return False


def process_metadata(
    video_path: str,
    output_path: str,
    mode: str = "strip",
) -> bool:
    """Process video metadata based on mode.

    Args:
        video_path: Input video path.
        output_path: Output video path.
        mode: "strip" to remove all metadata, "spoof" to replace with fake data.

    Returns:
        True if successful.
    """
    if mode == "strip":
        return strip_metadata(video_path, output_path)
    elif mode == "spoof":
        return spoof_metadata(video_path, output_path)
    else:
        logger.warning(f"Unknown metadata mode: {mode}")
        return False


def get_current_metadata(video_path: str) -> Dict:
    """Read current metadata from video using ffprobe or ffmpeg fallback.

    Returns dict with metadata fields found.
    """
    ffprobe = get_ffprobe()

    # If ffprobe is available, use it (preferred)
    if ffprobe:
        try:
            result = subprocess.run(
                [
                    ffprobe,
                    "-v", "quiet",
                    "-print_format", "json",
                    "-show_format",
                    "-show_streams",
                    video_path,
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if result.returncode == 0:
                return _parse_ffprobe_output(result.stdout)
        except Exception as e:
            logger.warning(f"ffprobe failed: {e}, trying ffmpeg fallback")

    # Fallback: use ffmpeg -i to read metadata (outputs to stderr)
    try:
        result = subprocess.run(
            [
                get_ffmpeg(),
                "-i", video_path,
                "-f", "ffmetadata",
                "-y", "/dev/null",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        # ffmpeg -i always returns non-zero but prints metadata to stderr
        return _parse_ffmpeg_stderr(result.stderr)
    except Exception as e:
        logger.warning(f"Failed to read metadata: {e}")
        return {}


def _parse_ffprobe_output(stdout: str) -> Dict:
    """Parse ffprobe JSON output into metadata dict."""
    data = json.loads(stdout)
    metadata = {}
    if "format" in data and "tags" in data["format"]:
        metadata["format"] = data["format"]["tags"]
    for stream in data.get("streams", []):
        if "tags" in stream:
            stream_type = stream.get("codec_type", "unknown")
            metadata[f"stream_{stream_type}"] = stream["tags"]
    return metadata


def _parse_ffmpeg_stderr(stderr: str) -> Dict:
    """Parse ffmpeg -i stderr output to extract metadata tags."""
    metadata = {}
    in_metadata = False
    for line in stderr.splitlines():
        stripped = line.strip()
        if stripped.startswith("Metadata:"):
            in_metadata = True
            continue
        if in_metadata and ":" in stripped:
            # Lines like "  creation_time   : 2024-01-15T10:30:00.000000Z"
            if stripped.startswith("Duration") or stripped.startswith("Stream"):
                in_metadata = False
                continue
            key, _, val = stripped.partition(":")
            key = key.strip()
            val = val.strip()
            if key and val:
                metadata[key] = val
        elif in_metadata and not stripped:
            in_metadata = False
    return metadata
