import tempfile
import unittest
import subprocess
from pathlib import Path

import cv2
import numpy as np

from backend.core.job_manager import Job
from backend.core.ffmpeg_path import get_ffmpeg
from backend.core.video_io import get_video_info, has_audio_stream
from backend.pipeline.orchestrator import run_pipeline


class MediaToolsPipelineTests(unittest.TestCase):
    @staticmethod
    def _create_video_with_audio(path):
        subprocess.run([
            get_ffmpeg(), "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=c=blue:s=64x48:r=12:d=1",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            "-shortest", "-y", str(path),
        ], check=True)

    def test_image_runs_without_any_model_attack(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.png"
            image = np.full((12, 16, 3), 127, dtype=np.uint8)
            self.assertTrue(cv2.imwrite(str(source), image))
            job = Job(
                job_id="media-tools-image",
                video_id="upload-image",
                workspace_root=root,
                config={
                    "hide_mode": "media_tools",
                    "media_kind": "image",
                    "visual_noise_enabled": True,
                    "visual_noise_type": "uniform",
                    "visual_noise_intensity": 0.2,
                    "metadata_clean": True,
                    "metadata_mode": "strip",
                },
            )

            result = run_pipeline(job, str(source), manage_job_lifecycle=False)

            self.assertEqual(result["hide_mode"], "media_tools")
            self.assertEqual(result["media_kind"], "image")
            self.assertTrue(result["is_image"])
            self.assertFalse(result["model_processing"])
            self.assertTrue(job.output_image_path.is_file())
            output = cv2.imread(str(job.output_image_path), cv2.IMREAD_COLOR)
            self.assertEqual(output.shape, image.shape)
            self.assertFalse(np.array_equal(output, image))
            self.assertTrue(result["metadata"]["success"])

    def test_video_metadata_only_preserves_decodable_video_and_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.mp4"
            self._create_video_with_audio(source)
            job = Job(
                job_id="media-tools-video",
                video_id="upload-video",
                workspace_root=root,
                config={
                    "hide_mode": "media_tools",
                    "media_kind": "video",
                    "visual_noise_enabled": False,
                    "metadata_clean": True,
                    "metadata_mode": "strip",
                },
            )

            result = run_pipeline(job, str(source), manage_job_lifecycle=False)

            output_info = get_video_info(str(job.output_video_path))
            self.assertGreater(output_info["duration_sec"], 0)
            self.assertTrue(has_audio_stream(str(job.output_video_path)))
            self.assertFalse(result["model_processing"])
            self.assertTrue(result["metadata"]["success"])

    def test_video_visual_noise_streams_frames_and_preserves_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.mp4"
            self._create_video_with_audio(source)
            job = Job(
                job_id="media-tools-video-noise",
                video_id="upload-video-noise",
                workspace_root=root,
                config={
                    "hide_mode": "media_tools",
                    "media_kind": "video",
                    "visual_noise_enabled": True,
                    "visual_noise_type": "gaussian",
                    "visual_noise_intensity": 0.15,
                    "metadata_clean": False,
                },
            )

            result = run_pipeline(job, str(source), manage_job_lifecycle=False)

            output_info = get_video_info(str(job.output_video_path))
            self.assertGreater(output_info["duration_sec"], 0)
            self.assertTrue(has_audio_stream(str(job.output_video_path)))
            self.assertTrue(result["visual_noise"]["enabled"])
            self.assertFalse(result["model_processing"])


if __name__ == "__main__":
    unittest.main()
