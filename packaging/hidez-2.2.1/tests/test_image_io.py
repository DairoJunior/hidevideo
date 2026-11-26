"""Image paths must work under accented and non-Latin Windows directories."""
from pathlib import Path
import sys
import tempfile
import unittest
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'standalone/image-engine/source/engine'))
from backend.core.image_io import read_image, write_image


class UnicodeImageIOTest(unittest.TestCase):
    def test_unicode_png_roundtrip_preserves_bgr_pixels(self):
        with tempfile.TemporaryDirectory(prefix='hidez-a\u00e7\u00e3o-\u6d4b\u8bd5-') as directory:
            destination = Path(directory) / 'Jo\u00e3o-\u6d4b\u8bd5.png'
            expected = np.arange(18 * 23 * 3, dtype=np.uint8).reshape((18, 23, 3))
            self.assertTrue(write_image(destination, expected))
            np.testing.assert_array_equal(read_image(destination), expected)

    def test_missing_or_invalid_image_returns_none(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / 'missing.png'
            self.assertIsNone(read_image(file))
            file.write_bytes(b'not an image')
            self.assertIsNone(read_image(file))

    def test_missing_output_directory_reports_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'missing/image.png'
            self.assertFalse(write_image(output, np.zeros((2, 2, 3), dtype=np.uint8)))


if __name__ == '__main__':
    unittest.main()
