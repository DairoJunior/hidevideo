import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
    @patch("backend.models.nsfw_wrapper.MODELS_DIR")
    def test_strict_classifier_rejects_missing_fine_tuned_weights(self, models_dir):
        from backend.models.nsfw_wrapper import nsfw_classify_strict

        with tempfile.TemporaryDirectory() as tmp:
            models_dir.__truediv__.side_effect = lambda name: Path(tmp) / name

            with self.assertRaises(ContentScreeningUnavailable):
                nsfw_classify_strict([object()])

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
