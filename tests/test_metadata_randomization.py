import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

from backend.core.image_metadata import process_image_metadata
from backend.core.metadata_cleaner import spoof_metadata


PROFILES = [
    {
        "make": "Apple",
        "model": "iPhone 15 Pro",
        "software": "18.2",
        "city": "São Paulo",
        "latitude": -23.5511,
        "longitude": -46.6322,
        "creation_time": "2026-08-12T10:11:12",
        "encoder": "Lavf60.16.100",
    },
    {
        "make": "Google",
        "model": "Pixel 8 Pro",
        "software": "Android 14",
        "city": "Tokyo",
        "latitude": 35.6755,
        "longitude": 139.6511,
        "creation_time": "2026-08-11T18:19:20",
        "encoder": "Lavf59.27.100",
    },
]


class SequentialProfileFactory:
    def __init__(self):
        self._profiles = iter(PROFILES)

    def __call__(self):
        return next(self._profiles)


class MetadataRandomizationTests(unittest.TestCase):
    def test_each_image_requests_and_writes_a_fresh_spoof_profile(self):
        with TemporaryDirectory() as root:
            source = Path(root) / "source.png"
            first = Path(root) / "first.png"
            second = Path(root) / "second.png"
            Image.new("RGB", (4, 4), (10, 20, 30)).save(source)
            factory = SequentialProfileFactory()

            self.assertTrue(
                process_image_metadata(
                    str(source), str(first), mode="spoof", profile_factory=factory
                )
            )
            self.assertTrue(
                process_image_metadata(
                    str(source), str(second), mode="spoof", profile_factory=factory
                )
            )

            with Image.open(first) as image:
                first_info = dict(image.info)
            with Image.open(second) as image:
                second_info = dict(image.info)

            self.assertEqual(first_info["Model"], "iPhone 15 Pro")
            self.assertEqual(second_info["Model"], "Pixel 8 Pro")
            self.assertNotEqual(first_info["Location"], second_info["Location"])
            self.assertNotEqual(first_info["Creation Time"], second_info["Creation Time"])

    def test_each_video_requests_and_applies_a_fresh_spoof_profile(self):
        factory = SequentialProfileFactory()
        commands = []

        def run_ffmpeg(command, **_kwargs):
            commands.append(command)
            return type("Result", (), {"returncode": 0, "stderr": ""})()

        with patch("backend.core.metadata_cleaner.subprocess.run", side_effect=run_ffmpeg):
            self.assertTrue(
                spoof_metadata("source.mp4", "first.mp4", profile_factory=factory)
            )
            self.assertTrue(
                spoof_metadata("source.mp4", "second.mp4", profile_factory=factory)
            )

        first_command = " ".join(commands[0])
        second_command = " ".join(commands[1])
        self.assertIn("model=iPhone 15 Pro", first_command)
        self.assertIn("model=Pixel 8 Pro", second_command)
        self.assertIn("location-eng=São Paulo", first_command)
        self.assertIn("location-eng=Tokyo", second_command)
        self.assertNotEqual(first_command, second_command)


if __name__ == "__main__":
    unittest.main()
