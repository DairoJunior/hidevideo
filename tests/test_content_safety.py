import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from backend.core.content_safety import ContentScreeningUnavailable, screen_video_content
from backend.core.job_manager import Job, JobManager, JobStatus


class _Repository:
    def __init__(self, job):
        self.job = job

    def get(self, job_id):
        return self.job if self.job.job_id == job_id else None

    def save(self, job):
        self.job = job


class ContentSafetyTests(unittest.TestCase):
    def test_strict_classifier_does_not_accept_trainable_task_artifact(self):
        from backend.models import nsfw_wrapper

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "nsfw").mkdir()
            (root / "nsfw/nsfw_mobilenetv2.pt").write_bytes(b"task weights")
            (root / "nsfw_mobilenetv2.pt").write_bytes(b"legacy task weights")
            with patch.object(nsfw_wrapper, "MODELS_DIR", root):
                with self.assertRaises(ContentScreeningUnavailable):
                    nsfw_wrapper.nsfw_classify_strict([object()])

    @patch("backend.models.nsfw_wrapper.MODELS_DIR")
    def test_strict_classifier_rejects_missing_verified_weights(self, models_dir):
        from backend.models.nsfw_wrapper import nsfw_classify_strict

        with tempfile.TemporaryDirectory() as tmp:
            models_dir.__truediv__.side_effect = lambda name: Path(tmp) / name

            with self.assertRaises(ContentScreeningUnavailable):
                nsfw_classify_strict([object()])

    @patch("backend.models.nsfw_wrapper.cv2.dnn.readNet")
    @patch("backend.models.nsfw_wrapper.MODELS_DIR")
    def test_strict_classifier_uses_yahoo_open_nsfw_artifacts(
        self, models_dir, read_net
    ):
        from backend.models import nsfw_wrapper

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "open_nsfw").mkdir()
            definition = root / "open_nsfw/deploy.prototxt"
            weights = root / "open_nsfw/resnet_50_1by2_nsfw.caffemodel"
            definition.write_text("definition")
            weights.write_bytes(b"weights")
            models_dir.__truediv__.side_effect = lambda name: root / name
            net = Mock()
            net.forward.return_value = np.array([[0.2, 0.8]], dtype=np.float32)
            read_net.return_value = net
            nsfw_wrapper._strict_nsfw_net = None

            try:
                result = nsfw_wrapper.nsfw_classify_strict(
                    [np.zeros((240, 320, 3), dtype=np.uint8)]
                )
            finally:
                nsfw_wrapper._strict_nsfw_net = None

        read_net.assert_called_once_with(str(weights), str(definition))
        self.assertAlmostEqual(result[0]["nsfw_score"], 0.8, places=5)
        self.assertEqual(result[0]["label"], "nsfw")

    @patch(
        "backend.core.content_safety.sample_video_frames",
        return_value=[object(), object()],
    )
    def test_blocks_when_any_sample_crosses_threshold(self, _sample):
        result = screen_video_content(
            "input.mp4",
            threshold=0.85,
            classifier=lambda frames: [
                {"nsfw_score": 0.2},
                {"nsfw_score": 0.91},
            ],
        )

        self.assertTrue(result.blocked)
        self.assertEqual(result.max_score, 0.91)
        self.assertEqual(result.sampled_frames, 2)

    @patch(
        "backend.core.content_safety.sample_video_frames",
        return_value=[object()],
    )
    def test_allows_safe_samples(self, _sample):
        result = screen_video_content(
            "input.mp4",
            classifier=lambda frames: [{"nsfw_score": 0.1}],
        )

        self.assertFalse(result.blocked)

    def test_mark_blocked_uses_stable_reason_code(self):
        repository = _Repository(Job(job_id="job-1", video_id="video-1"))
        manager = JobManager(repository)

        manager.mark_blocked("job-1", "content_policy_blocked")

        self.assertEqual(repository.job.status, JobStatus.BLOCKED)
        self.assertEqual(repository.job.error, "content_policy_blocked")


if __name__ == "__main__":
    unittest.main()
