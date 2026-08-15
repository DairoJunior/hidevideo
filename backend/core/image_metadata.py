"""Metadata removal and replacement for processed PNG images."""

import logging
from pathlib import Path

from PIL import Image, PngImagePlugin

from backend.core.metadata_profile import generate_spoof_profile

logger = logging.getLogger(__name__)


def _save_without_metadata(input_path: str, output_path: str, pnginfo=None) -> None:
    """Decode the image and save only pixels plus explicitly supplied metadata."""
    with Image.open(input_path) as source:
        source.load()
        pixels = source.copy()
    pixels.save(output_path, format="PNG", pnginfo=pnginfo)


def process_image_metadata(
    input_path: str,
    output_path: str,
    mode: str = "strip",
    profile_factory=generate_spoof_profile,
) -> bool:
    """Strip original image metadata or replace it with non-identifying data."""
    try:
        if mode == "strip":
            _save_without_metadata(input_path, output_path)
            return True
        if mode != "spoof":
            logger.warning("Unknown image metadata mode: %s", mode)
            return False

        profile = profile_factory()

        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("Make", profile["make"])
        metadata.add_text("Model", profile["model"])
        metadata.add_text("Software", profile["software"])
        metadata.add_text(
            "Location",
            f"{profile['city']} ({profile['latitude']:+.4f}, {profile['longitude']:+.4f})",
        )
        metadata.add_text("Creation Time", profile["creation_time"])
        _save_without_metadata(input_path, output_path, pnginfo=metadata)
        return True
    except (OSError, ValueError) as exc:
        Path(output_path).unlink(missing_ok=True)
        logger.warning("Image metadata processing failed: %s", exc)
        return False
