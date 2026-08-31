"""Metadata removal and replacement for processed PNG images."""

import logging
import shutil
from pathlib import Path

from PIL import Image, PngImagePlugin

from backend.core.metadata_profile import generate_spoof_profile
from backend.core.metadata_profiles import normalize_metadata_mode, resolve_metadata_profile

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
    seed=None,
    include_location: bool = False,
) -> bool:
    """Preserve, remove, or explicitly simulate image metadata."""
    try:
        normalized = normalize_metadata_mode(mode)
        if normalized == "preserve":
            shutil.copyfile(input_path, output_path)
            return True
        if normalized == "strip":
            _save_without_metadata(input_path, output_path)
            return True
        profile = (
            profile_factory()
            if mode == "spoof" and profile_factory is not generate_spoof_profile
            else resolve_metadata_profile(
                normalized, seed=seed, include_location=include_location
            )
        )

        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("Make", profile["make"])
        metadata.add_text("Model", profile["model"])
        metadata.add_text("Software", profile["software"])
        metadata.add_text("HideVideo Profile Origin", "simulated")
        # The legacy ``spoof`` option always emitted a location. Keep that
        # observable contract while the new explicit simulation modes make
        # location opt-in.
        if mode == "spoof" and "latitude" not in profile:
            profile = resolve_metadata_profile(normalized, seed=seed, include_location=True)
        if include_location or mode == "spoof" or "latitude" in profile:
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
