"""Remove, preserve, or explicitly simulate metadata for local media tests."""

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
from backend.core.metadata_profiles import (
    normalize_metadata_mode,
    resolve_metadata_profile,
)

logger = logging.getLogger(__name__)

_SENSITIVE_METADATA_FIELDS = frozenset({
    "creation_time", "date", "gps", "location", "location-eng",
    "com.apple.quicktime.location.iso6709", "make", "model", "software",
    "comment", "copyright", "artist", "description",
})


def _flatten_metadata_fields(metadata: Dict) -> Dict[str, str]:
    flattened: Dict[str, str] = {}
    for key, value in metadata.items():
        if isinstance(value, dict):
            flattened.update(_flatten_metadata_fields(value))
        elif value is not None:
            flattened[str(key).strip().lower()] = str(value)
    return flattened


def _residual_sensitive_fields(path: str) -> List[str]:
    fields = _flatten_metadata_fields(get_current_metadata(path))
    return sorted(key for key in fields if key in _SENSITIVE_METADATA_FIELDS)


def metadata_processing_succeeded(result) -> bool:
    """Read structured evidence while accepting legacy boolean test doubles."""
    if isinstance(result, dict):
        return bool(result.get("success"))
    return bool(result)


def metadata_processing_report(result, mode: str) -> Dict:
    """Normalize structured and legacy results for persisted job evidence."""
    if isinstance(result, dict):
        return dict(result)
    normalized = normalize_metadata_mode(mode)
    origins = {
        "preserve": "original",
        "strip": "removed",
        "simulate_iphone": "simulated",
        "simulate_mobile": "simulated",
    }
    return {
        "success": bool(result),
        "mode": normalized,
        "profile_origin": origins[normalized],
        "profile": {},
    }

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


def preserve_metadata(video_path: str, output_path: str) -> bool:
    """Copy streams and their existing metadata without re-encoding."""
    try:
        result = subprocess.run(
            [get_ffmpeg(), "-i", video_path, "-map", "0", "-c", "copy", "-y", output_path],
            capture_output=True,
            text=True,
            timeout=120,
        )
        return result.returncode == 0
    except (subprocess.TimeoutExpired, FileNotFoundError) as exc:
        logger.warning("Metadata preserve error: %s", exc)
        return False


def simulate_metadata(
    video_path: str,
    output_path: str,
    mode: str,
    seed: Optional[int] = None,
    include_location: bool = False,
) -> Dict:
    """Apply a profile whose synthetic origin is retained in the report."""
    profile = resolve_metadata_profile(
        mode, seed=seed, include_location=include_location
    )
    metadata_args = [
        "-metadata", f"creation_time={profile['creation_time']}",
        "-metadata", f"make={profile['make']}",
        "-metadata", f"model={profile['model']}",
        "-metadata", f"software={profile['software']}",
        "-metadata", f"os_name={profile['os_name']}",
        "-metadata", f"encoder={profile['encoder']}",
        "-metadata", "hidevideo_profile_origin=simulated",
        "-metadata:s:v", f"creation_time={profile['creation_time']}",
        "-metadata:s:v", "handler_name=VideoHandler",
    ]
    if include_location:
        lat = profile["latitude"]
        lon = profile["longitude"]
        metadata_args.extend([
            "-metadata", f"location={lat:+.4f}{lon:+.4f}/",
            "-metadata", f"location-eng={profile['city']}",
            "-metadata",
            f"com.apple.quicktime.location.ISO6709={lat:+.4f}{lon:+.4f}+000.000/",
        ])
    try:
        result = subprocess.run(
            [
                get_ffmpeg(), "-i", video_path, "-map", "0",
                "-map_metadata", "-1", "-movflags", "use_metadata_tags", *metadata_args,
                "-c", "copy", "-y", output_path,
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        command_succeeded = result.returncode == 0
    except (subprocess.TimeoutExpired, FileNotFoundError) as exc:
        logger.warning("Simulated metadata error: %s", exc)
        command_succeeded = False
    written_fields = (
        _flatten_metadata_fields(get_current_metadata(output_path))
        if command_succeeded else {}
    )
    expected = {
        "make": str(profile["make"]),
        "model": str(profile["model"]),
        "software": str(profile["software"]),
        "hidevideo_profile_origin": "simulated",
    }
    post_write_verified = command_succeeded and all(
        written_fields.get(key) == value for key, value in expected.items()
    )
    success = bool(command_succeeded and post_write_verified)
    return {
        "success": success,
        "mode": normalize_metadata_mode(mode),
        "profile_origin": "simulated",
        "profile_version": profile.get("profile_version", "2026.08"),
        "verification": {
            "strip_first": True,
            "expected_fields_written": post_write_verified,
            "post_write_verified": post_write_verified,
        },
        "profile": {
            "make": profile["make"],
            "model": profile["model"],
            "location_included": include_location,
        },
    }


def process_metadata(
    video_path: str,
    output_path: str,
    mode: str = "strip",
    seed: Optional[int] = None,
    include_location: bool = False,
) -> Dict:
    """Process video metadata based on mode.

    Args:
        video_path: Input video path.
        output_path: Output video path.
        mode: preserve, strip, simulate_iphone, or simulate_mobile. The old
            spoof value is accepted as an alias for simulate_mobile.

    Returns:
        Structured evidence including success, normalized mode, and origin.
    """
    normalized = normalize_metadata_mode(mode)
    if normalized == "preserve":
        success = preserve_metadata(video_path, output_path)
        return {
            "success": success,
            "mode": normalized,
            "profile_origin": "original",
            "profile_version": None,
            "verification": {"stream_copy_completed": success},
            "profile": {},
        }
    if normalized == "strip":
        command_succeeded = strip_metadata(video_path, output_path)
        residual = _residual_sensitive_fields(output_path) if command_succeeded else []
        success = bool(command_succeeded and not residual)
        return {
            "success": success,
            "mode": normalized,
            "profile_origin": "removed",
            "profile_version": None,
            "verification": {
                "metadata_map_removed": success,
                "residual_sensitive_fields": residual,
            },
            "profile": {},
        }
    return simulate_metadata(
        video_path,
        output_path,
        normalized,
        seed=seed,
        include_location=include_location,
    )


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
