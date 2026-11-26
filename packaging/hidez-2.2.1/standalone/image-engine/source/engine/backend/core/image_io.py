"""Decode/encode with OpenCV while Python handles Unicode filesystem paths."""
from pathlib import Path
import cv2
import numpy as np


def read_image(filename, flags=cv2.IMREAD_COLOR):
    try:
        encoded = np.frombuffer(Path(filename).read_bytes(), dtype=np.uint8)
        return cv2.imdecode(encoded, flags) if encoded.size else None
    except (OSError, cv2.error):
        return None


def write_image(filename, image):
    destination = Path(filename)
    success, encoded = cv2.imencode(destination.suffix, image)
    if not success:
        return False
    try:
        destination.write_bytes(encoded.tobytes())
    except OSError:
        return False
    return True
