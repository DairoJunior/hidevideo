import unittest
from unittest.mock import Mock, patch

import numpy as np


class _Capture:
    def __init__(self):
        self.frames = [np.zeros((2, 2, 3), dtype=np.uint8) for _ in range(3)]

    def isOpened(self):
        return True

    def get(self, prop):
        import cv2

        return {
            cv2.CAP_PROP_FRAME_COUNT: 1000,
            cv2.CAP_PROP_FRAME_WIDTH: 2,
            cv2.CAP_PROP_FRAME_HEIGHT: 2,
        }.get(prop, 0)

    def read(self):
        if not self.frames:
            return False, None
        return True, self.frames.pop(0)

    def release(self):
        pass


class _Writer:
    def write(self, frame):
        pass

    def release(self):
        pass


class StreamingProgressTests(unittest.TestCase):
    @patch("backend.pipeline.video_reconstructor.reencode_to_h264")
    @patch("backend.pipeline.video_reconstructor.cv2.VideoWriter", return_value=_Writer())
    @patch("backend.pipeline.video_reconstructor.cv2.VideoCapture", return_value=_Capture())
    def test_reports_slow_frame_progress_before_one_hundred_frames(
        self, _capture, _writer, reencode
    ):
        from backend.pipeline.video_reconstructor import reconstruct_streaming

        reencode.return_value = "output.mp4"
        progress = Mock()

        reconstruct_streaming(
            video_path="input.mp4",
            output_path="output.mp4",
            fps=30.0,
            apply_fn=lambda frame: frame,
            progress_callback=progress,
            progress_base=10,
            progress_range=80,
        )

        streaming_messages = [
            call.args[1]
            for call in progress.call_args_list
            if call.args[1].startswith("Streaming frame")
        ]
        self.assertEqual(
            streaming_messages,
            ["Streaming frame 1/1000"],
        )


if __name__ == "__main__":
    unittest.main()
