"""Metadata removal and replacement for processed PNG images."""

import datetime
import logging
import random
from pathlib import Path

from PIL import Image, PngImagePlugin

from backend.core.metadata_cleaner import COMMON_DEVICES, COMMON_LOCATIONS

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
) -> bool:
    """Strip original image metadata or replace it with non-identifying data."""
    try:
        if mode == "strip":
            _save_without_metadata(input_path, output_path)
            return True
        if mode != "spoof":
            logger.warning("Unknown image metadata mode: %s", mode)
            return False

        device = random.choice(COMMON_DEVICES)
        location = random.choice(COMMON_LOCATIONS)
        created = datetime.datetime.now() - datetime.timedelta(
            days=random.randint(0, 6),
            hours=random.randint(0, 14),
            minutes=random.randint(0, 59),
        )
        lat = location["lat"] + random.uniform(-0.005, 0.005)
        lon = location["lon"] + random.uniform(-0.005, 0.005)

        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("Make", device["make"])
        metadata.add_text("Model", device["model"])
        metadata.add_text("Software", device["software"])
        metadata.add_text("Location", f"{location['city']} ({lat:+.4f}, {lon:+.4f})")
        metadata.add_text("Creation Time", created.strftime("%Y-%m-%dT%H:%M:%S"))
        _save_without_metadata(input_path, output_path, pnginfo=metadata)
        return True
    except (OSError, ValueError) as exc:
        Path(output_path).unlink(missing_ok=True)
        logger.warning("Image metadata processing failed: %s", exc)
        return False
