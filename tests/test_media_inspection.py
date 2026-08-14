import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image


class _Store:
    def __init__(self, source):
        self.source = Path(source)
        self.downloads = []

    def download_file(self, key, destination):
        self.downloads.append((key, Path(destination)))
        with self.source.open("rb") as source, Path(destination).open("wb") as target:
            while True:
                chunk = source.read(1024)
                if not chunk:
                    break
                target.write(chunk)
        return type("Metadata", (), {
            "key": key,
            "size": self.source.stat().st_size,
            "etag": "etag",
        })()


class MediaInspectionTests(unittest.TestCase):
    def test_valid_image_is_streamed_hashed_and_workspace_is_removed(self):
        from backend.core.media_inspection import inspect_object

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.png"
            Image.new("RGB", (64, 48), "blue").save(source)
            workspace = root / "validation"
            store = _Store(source)

            with patch.object(Path, "read_bytes", side_effect=AssertionError("whole file read")):
                result = inspect_object({
                    "object_key": "uploads/u/id/original.png",
                    "kind": "image",
                    "expected_size": source.stat().st_size,
                }, store, workspace)

            self.assertEqual(result.media_facts, {"width": 64, "height": 48})
            self.assertEqual(len(result.sha256), 64)
            self.assertEqual(result.byte_size, source.stat().st_size)
            self.assertEqual(list(workspace.glob("*")), [])

    def test_invalid_signature_is_rejected_and_workspace_is_removed(self):
        from backend.core.media_inspection import inspect_object

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "fake.mp4"
            source.write_bytes(b"not-a-video")
            workspace = root / "validation"

            with self.assertRaisesRegex(ValueError, "signature"):
                inspect_object({
                    "object_key": "uploads/u/id/original.mp4",
                    "kind": "video",
                    "expected_size": source.stat().st_size,
                }, _Store(source), workspace)

            self.assertEqual(list(workspace.glob("*")), [])

    def test_downloaded_size_must_match_database_declaration(self):
        from backend.core.media_inspection import inspect_object

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.png"
            Image.new("RGB", (10, 10)).save(source)
            with self.assertRaisesRegex(ValueError, "size"):
                inspect_object({
                    "object_key": "uploads/u/id/original.png",
                    "kind": "image",
                    "expected_size": source.stat().st_size + 1,
                }, _Store(source), Path(directory) / "validation")


if __name__ == "__main__":
    unittest.main()
