"""Metadata cleaner: strip or spoof video metadata to avoid detection."""

import json
import logging
import random
import subprocess
from pathlib import Path
from typing import Dict, List, Optional

from backend.core.ffmpeg_path import get_ffmpeg, get_ffprobe

logger = logging.getLogger(__name__)

# Common device models that platforms see constantly (whitelisted devices)
COMMON_DEVICES = [
    {"make": "Apple", "model": "iPhone 15 Pro", "software": "18.2"},
    {"make": "Apple", "model": "iPhone 14", "software": "17.7"},
    {"make": "Apple", "model": "iPhone 13", "software": "17.6.1"},
    {"make": "Samsung", "model": "SM-S928B", "software": "One UI 6.1"},
    {"make": "Samsung", "model": "SM-S921B", "software": "One UI 6.0"},
    {"make": "Samsung", "model": "SM-G991B", "software": "One UI 5.1"},
    {"make": "Google", "model": "Pixel 8 Pro", "software": "Android 14"},
    {"make": "Google", "model": "Pixel 7", "software": "Android 14"},
    {"make": "Xiaomi", "model": "2312DRA50G", "software": "MIUI 14"},
]

# Busy cities with high upload volume (blend in with normal traffic)
COMMON_LOCATIONS = [
    {"lat": 40.7128, "lon": -74.0060, "city": "New York"},
    {"lat": 34.0522, "lon": -118.2437, "city": "Los Angeles"},
    {"lat": 51.5074, "lon": -0.1278, "city": "London"},
    {"lat": 48.8566, "lon": 2.3522, "city": "Paris"},
    {"lat": 35.6762, "lon": 139.6503, "city": "Tokyo"},
    {"lat": -23.5505, "lon": -46.6333, "city": "São Paulo"},
    {"lat": 19.4326, "lon": -99.1332, "city": "Mexico City"},
    {"lat": 55.7558, "lon": 37.6173, "city": "Moscow"},
    {"lat": 1.3521, "lon": 103.8198, "city": "Singapore"},
    {"lat": 28.6139, "lon": 77.2090, "city": "New Delhi"},
    {"lat": 37.5665, "lon": 126.9780, "city": "Seoul"},
    {"lat": 41.0082, "lon": 28.9784, "city": "Istanbul"},
    {"lat": 25.2048, "lon": 55.2708, "city": "Dubai"},
    {"lat": -33.8688, "lon": 151.2093, "city": "Sydney"},
    {"lat": 52.5200, "lon": 13.4050, "city": "Berlin"},
]

# Common encoder strings that look organic
COMMON_ENCODERS = [
    "Lavf60.16.100",
    "Lavf58.76.100",
    "Lavf59.27.100",
]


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
    if device is None:
        device = random.choice(COMMON_DEVICES)
    if location is None:
        location = random.choice(COMMON_LOCATIONS)

    # Generate realistic creation date (within last 7 days)
    import datetime
    days_ago = random.randint(0, 6)
    hours = random.randint(8, 22)  # Daytime recording
    minutes = random.randint(0, 59)
    creation_date = (
        datetime.datetime.now() - datetime.timedelta(days=days_ago)
    ).replace(hour=hours, minute=minutes, second=random.randint(0, 59))
    date_str = creation_date.strftime("%Y-%m-%dT%H:%M:%S")

    # Add small random offset to GPS (within ~500m)
    lat = location["lat"] + random.uniform(-0.005, 0.005)
    lon = location["lon"] + random.uniform(-0.005, 0.005)

    # Build ffmpeg metadata arguments
    metadata_args = [
        "-metadata", f"creation_time={date_str}",
        "-metadata", f"make={device['make']}",
        "-metadata", f"model={device['model']}",
        "-metadata", f"software={device['software']}",
        "-metadata", f"location={lat:+.4f}{lon:+.4f}/",
        "-metadata", f"location-eng={location['city']}",
        "-metadata", f"com.apple.quicktime.location.ISO6709={lat:+.4f}{lon:+.4f}+000.000/",
        "-metadata", "handler_name=VideoHandle",
        "-metadata", f"encoder={random.choice(COMMON_ENCODERS)}",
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
                f"Metadata spoofed: device={device['make']} {device['model']}, "
                f"location={location['city']}, date={date_str}"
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
