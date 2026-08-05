"""Resolve ffmpeg/ffprobe binary paths.

Tries system PATH first, falls back to imageio-ffmpeg bundled binary.
"""

import logging
import os
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)

_ffmpeg_path = None
_ffprobe_path = None


def bundled_ffmpeg() -> str:
    """Return an explicitly bundled ffmpeg when configured and present."""
    configured = os.environ.get("ADVERSARIAL_VIDEO_FFMPEG")
    if configured and Path(configured).is_file():
        return configured
    resource_root = os.environ.get("ADVERSARIAL_VIDEO_RESOURCE_DIR")
    if resource_root:
        name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
        candidate = Path(resource_root) / "bin" / name
        if candidate.is_file():
            return str(candidate)
    return ""


def get_ffmpeg() -> str:
    """Return path to ffmpeg binary."""
    global _ffmpeg_path
    if _ffmpeg_path is not None:
        return _ffmpeg_path

    packaged = bundled_ffmpeg()
    if packaged:
        _ffmpeg_path = packaged
        logger.info(f"Using bundled ffmpeg: {packaged}")
        return _ffmpeg_path

    # Try system PATH first
    system = shutil.which("ffmpeg")
    if system:
        _ffmpeg_path = system
        logger.info(f"Using system ffmpeg: {system}")
        return _ffmpeg_path

    # Fallback to imageio-ffmpeg bundled binary
    try:
        import imageio_ffmpeg
        bundled = imageio_ffmpeg.get_ffmpeg_exe()
        _ffmpeg_path = bundled
        logger.info(f"Using imageio-ffmpeg bundled ffmpeg: {bundled}")
        return _ffmpeg_path
    except ImportError:
        pass

    # Last resort: just return "ffmpeg" and let subprocess raise FileNotFoundError
    logger.warning("ffmpeg not found in PATH or imageio-ffmpeg")
    _ffmpeg_path = "ffmpeg"
    return _ffmpeg_path


def get_ffprobe() -> str:
    """Return path to ffprobe binary.

    Falls back to using ffmpeg with -show_format if ffprobe is not available.
    """
    global _ffprobe_path
    if _ffprobe_path is not None:
        return _ffprobe_path

    # Try system PATH
    system = shutil.which("ffprobe")
    if system:
        _ffprobe_path = system
        logger.info(f"Using system ffprobe: {system}")
        return _ffprobe_path

    # ffprobe is not bundled with imageio-ffmpeg, so return None
    _ffprobe_path = ""
    logger.info("ffprobe not found, will use ffmpeg for metadata reading")
    return _ffprobe_path
