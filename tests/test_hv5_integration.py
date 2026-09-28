import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from backend.api.routes_process import ProcessRequest
from backend.core.content_safety import ContentSafetyResult
from backend.core.ffmpeg_path import get_ffmpeg
from backend.core.job_manager import Job
from backend.core.video_io import get_video_info
from backend.pipeline.orchestrator import run_pipeline


class HV5IntegrationTests(unittest.TestCase):
    def test_safe_video_reaches_validated_streaming_output_with_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "safe-source.mp4"
            self._make_fixture(source)

            request = ProcessRequest(
                video_id="video-1",
                hide_mode="hide_video_5",
                execution_route="cloud",
                metadata_clean=False,
                lsb_mode="cloak",
                lsb_intensity=0.6,
                lsb_affect_bits=1,
                hv5_diversity_intensity=0.3,
                hv5_compression_robust=True,
                hv5_ensemble_enabled=True,
                hv5_ensemble_profile="balanced",
            )
            job = Job(
                job_id="hv5-integration",
                video_id=request.video_id,
                owner_id="user-1",
                config=request.model_dump(exclude={"video_id", "execution_route"}),
                workspace_root=root,
            )
            identity_attack = Mock()
            identity_attack.perturb_frames.side_effect = (
                lambda frames, intermediate_transform=None: [
                    intermediate_transform(frame) if intermediate_transform else frame
                    for frame in frames
                ]
            )

            with patch(
                "backend.pipeline.hv5_pipeline.screen_video_content",
                return_value=ContentSafetyResult(False, 0.02, 4),
            ), patch(
                "backend.pipeline.hv5_pipeline.create_hv5_attack",
                return_value=identity_attack,
            ):
                result = run_pipeline(
                    job,
                    str(source),
                    manage_job_lifecycle=False,
                )

            output = Path(result["output_video"])
            self.assertTrue(output.is_file())
            source_info = get_video_info(str(source))
            output_info = get_video_info(str(output))
            self.assertLess(
                abs(output_info["duration_sec"] - source_info["duration_sec"]),
                1.0,
            )
            self.assertTrue(self._has_audio(source))
            self.assertTrue(self._has_audio(output))
            self.assertTrue(result["streaming"])
            self.assertNotIn("ensemble_models", result)

    @staticmethod
    def _make_fixture(path: Path) -> None:
        subprocess.run(
            [
                get_ffmpeg(),
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc=size=320x240:rate=12",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:sample_rate=44100",
                "-t",
                "2",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-shortest",
                str(path),
            ],
            check=True,
            capture_output=True,
        )

    @staticmethod
    def _has_audio(path: Path) -> bool:
        probe = subprocess.run(
            [get_ffmpeg(), "-i", str(path)],
            check=False,
            capture_output=True,
            text=True,
        )
        return "Audio:" in probe.stderr


if __name__ == "__main__":
    unittest.main()
