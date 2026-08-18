import io
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image

from backend.core.image_safety import validate_image_bytes
from backend.core.video_io import get_video_info, validate_video_facts


class MediaSafetyTests(unittest.TestCase):
    def test_zero_fps_is_reported_as_invalid_instead_of_dividing_by_zero(self):
        capture = MagicMock()
        capture.isOpened.return_value = True
        capture.get.side_effect = lambda prop: {
            5: 0,  # CAP_PROP_FPS
            3: 1920,  # CAP_PROP_FRAME_WIDTH
            4: 1080,  # CAP_PROP_FRAME_HEIGHT
            7: 30,  # CAP_PROP_FRAME_COUNT
            6: 0,  # CAP_PROP_FOURCC
        }.get(prop, 0)
        with patch("backend.core.video_io.cv2.VideoCapture", return_value=capture):
            facts = get_video_info("broken.mp4")
        self.assertEqual(facts["duration_sec"], 0)
        with self.assertRaisesRegex(ValueError, "Invalid video"):
            validate_video_facts(facts)

    def test_small_image_is_accepted(self):
        output = io.BytesIO()
        Image.new("RGB", (64, 48)).save(output, format="PNG")
        self.assertEqual(validate_image_bytes(output.getvalue()), {"width": 64, "height": 48})

    def test_decompression_bomb_dimensions_are_rejected_before_decode(self):
        fake = MagicMock()
        fake.__enter__.return_value.size = (100000, 100000)
        with patch("backend.core.image_safety.Image.open", return_value=fake):
            with self.assertRaisesRegex(ValueError, "dimensions exceed"):
                validate_image_bytes(b"fake")

    def test_video_decoded_memory_budget_is_enforced(self):
        with patch("backend.core.video_io.MAX_DECODED_VIDEO_BYTES", 1_000_000):
            with self.assertRaisesRegex(ValueError, "memory budget"):
                validate_video_facts({
                    "fps": 30, "width": 1920, "height": 1080,
                    "total_frames": 30, "duration_sec": 1,
                })

    def test_normal_video_facts_remain_supported(self):
        facts = {"fps": 30, "width": 1280, "height": 720, "total_frames": 300, "duration_sec": 10}
        self.assertIs(validate_video_facts(facts), facts)

    def test_ten_minute_full_hd_sixty_fps_video_matches_public_limit(self):
        facts = {
            "fps": 60,
            "width": 1080,
            "height": 1920,
            "total_frames": 36000,
            "duration_sec": 600,
        }
        self.assertIs(validate_video_facts(facts), facts)
