import unittest

from backend.auth.labels import progress_for_user, sanitize_for_user
from backend.auth.models import User


class ProgressVisibilityTests(unittest.TestCase):
    def setUp(self):
        self.admin = User(
            id="admin-id",
            username="admin@example.com",
            password_hash="hash",
            role="admin",
        )
        self.regular = User(
            id="user-id",
            username="user@example.com",
            password_hash="hash",
            role="user",
        )

    def test_admin_receives_technical_progress_unchanged(self):
        progress = progress_for_user(
            percent=42,
            stage="Perturbing keyframe 1382/1382",
            message="Running yolov8n",
            user=self.admin,
        )

        self.assertEqual(progress["stage"], "Perturbing keyframe 1382/1382")
        self.assertEqual(progress["message"], "Running yolov8n")

    def test_regular_user_receives_only_approved_generic_progress(self):
        expected = {
            0: "Preparando o vídeo",
            10: "Limpando o vídeo",
            25: "Criando informações de proteção",
            40: "Inserindo elementos de proteção",
            55: "Removendo informações sensíveis",
            70: "Blindando o vídeo contra análise",
            90: "Finalizando o vídeo",
            100: "Finalizando o vídeo",
        }

        for percent, generic_stage in expected.items():
            with self.subTest(percent=percent):
                progress = progress_for_user(
                    percent=percent,
                    stage="Perturbing keyframe 1382/1382",
                    message="Running yolov8n",
                    user=self.regular,
                )
                self.assertEqual(progress["stage"], generic_stage)
                self.assertEqual(progress["message"], generic_stage)
                self.assertNotIn("keyframe", progress["stage"])
                self.assertNotIn("yolov8n", progress["message"])


class FailureReasonVisibilityTests(unittest.TestCase):
    """``job.error`` is the one field that used to bypass the label map.

    A real failure from this pipeline reads
    ``model_artifact_missing:yolov8n.pt``, so a regular user whose job failed
    was handed the exact model name that every other field goes to lengths to
    hide. It is now routed through ``sanitize_for_user`` at all three places a
    client can read it: ``/api/status/{job_id}``, ``/api/results/{job_id}`` and
    the progress WebSocket.
    """

    REAL_ERROR = "model_artifact_missing:yolov8n.pt (PGD contra CLIP ViT-B/32)"

    def setUp(self):
        self.admin = User(
            id="admin-id",
            username="admin@example.com",
            password_hash="hash",
            role="admin",
        )
        self.regular = User(
            id="user-id",
            username="user@example.com",
            password_hash="hash",
            role="user",
        )

    def test_regular_user_never_sees_a_real_name_in_the_failure_reason(self):
        masked = sanitize_for_user(self.REAL_ERROR, self.regular)

        for real_name in ("yolov8n", "PGD", "CLIP", "ViT-B/32"):
            with self.subTest(real_name=real_name):
                self.assertNotIn(real_name, masked)

    def test_the_failure_reason_stays_useful_after_masking(self):
        """Masked, not blanked: the user still has to know what went wrong."""
        masked = sanitize_for_user(self.REAL_ERROR, self.regular)

        self.assertIn("model_artifact_missing", masked)
        self.assertIn("Modelo A", masked)
        self.assertIn("Método 1", masked)

    def test_admin_receives_the_real_failure_reason(self):
        self.assertEqual(
            sanitize_for_user(self.REAL_ERROR, self.admin), self.REAL_ERROR
        )

    def test_a_job_with_no_error_stays_null(self):
        """A successful job serialises ``"error": null``; masking must not turn
        that into a string."""
        for user in (self.admin, self.regular):
            with self.subTest(role=user.role):
                self.assertIsNone(sanitize_for_user(None, user))

    def test_status_route_masks_the_failure_reason(self):
        from backend.api.routes_results import _visible_error

        job = _StubJob(self.REAL_ERROR)

        self.assertEqual(_visible_error(job, self.admin), self.REAL_ERROR)
        self.assertNotIn("yolov8n", _visible_error(job, self.regular))
        self.assertIsNone(_visible_error(_StubJob(None), self.regular))


class _StubJob:
    """The one attribute ``_visible_error`` reads, without a database."""

    def __init__(self, error):
        self.error = error


if __name__ == "__main__":
    unittest.main()
