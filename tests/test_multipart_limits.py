import unittest

from backend import config
from backend.core.video_io import validate_video_facts


class MultipartLimitTests(unittest.TestCase):
    def test_video_longer_than_ten_minutes_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "600 second limit"):
            validate_video_facts({
                "fps": 30,
                "width": 1280,
                "height": 720,
                "total_frames": 18030,
                "duration_sec": 601,
            })

    def test_video_at_ten_minutes_remains_accepted(self):
        facts = {
            "fps": 30,
            "width": 1280,
            "height": 720,
            "total_frames": 18000,
            "duration_sec": 600,
        }
        self.assertIs(validate_video_facts(facts), facts)

    def test_product_duration_default_is_ten_minutes(self):
        self.assertEqual(config.MAX_VIDEO_DURATION_SEC, 600)

    def test_direct_upload_policy_is_bounded_for_thirty_users(self):
        self.assertEqual(config.MAX_VIDEO_SIZE_MB, 300)
        self.assertEqual(config.MULTIPART_PART_SIZE_BYTES, 16 * 1024 * 1024)
        self.assertEqual(config.MULTIPART_URL_TTL_SEC, 1800)
        self.assertEqual(config.MULTIPART_MAX_ACTIVE_FILES_PER_USER, 2)
        self.assertEqual(config.MULTIPART_MAX_ACTIVE_PARTS_PER_USER, 8)


if __name__ == "__main__":
    unittest.main()
