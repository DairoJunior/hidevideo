"""Cheap image-header validation before native decoders allocate pixels."""

from io import BytesIO
from pathlib import Path

from PIL import Image

from backend.config import MAX_IMAGE_DIMENSION, MAX_IMAGE_PIXELS


def _validate_size(width: int, height: int) -> dict:
    if width < 1 or height < 1:
        raise ValueError("Invalid image dimensions")
    if width > MAX_IMAGE_DIMENSION or height > MAX_IMAGE_DIMENSION:
        raise ValueError("Image dimensions exceed safety limit")
    if width * height > MAX_IMAGE_PIXELS:
        raise ValueError("Image pixel count exceeds safety limit")
    return {"width": width, "height": height}


def validate_image_bytes(content: bytes) -> dict:
    with Image.open(BytesIO(content)) as image:
        return _validate_size(*image.size)


def validate_image_file(path) -> dict:
    with Image.open(Path(path)) as image:
        return _validate_size(*image.size)
