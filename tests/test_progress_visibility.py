import unittest

from backend.auth.labels import error_for_user, progress_for_user, sanitize_for_user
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

    def test_raw_failures_are_visible_only_to_administrators(self):
        raw = "Traceback at /private/jobs/abc using yolov8n"

        self.assertEqual(error_for_user(raw, self.admin), raw)
        self.assertEqual(
            error_for_user(raw, self.regular),
            "Não foi possível concluir o processamento.",
        )

    def test_stable_public_failure_codes_have_safe_messages(self):
        self.assertEqual(
            error_for_user("content_screening_unavailable", self.regular),
            "A verificação de segurança está temporariamente indisponível.",
        )
        self.assertEqual(
            error_for_user("content_policy_blocked", self.regular),
            "Processamento bloqueado por conteúdo sensível.",
        )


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

    def test_status_route_withholds_the_failure_reason(self):
        """The status and results routes hand a regular user a fixed message.

        This used to go through ``sanitize_for_user``, which masked the model
        names inside the text and passed the rest through. ``error_for_user`` is
        stricter and is what the routes call now: a non-admin gets a whitelisted
        message or a generic one, never the diagnostic. The shape of a reason
        like ``model_artifact_missing:...`` is informative on its own, so
        masking the name inside it was not enough.
        """
        self.assertEqual(error_for_user(self.REAL_ERROR, self.admin), self.REAL_ERROR)

        shown = error_for_user(self.REAL_ERROR, self.regular)
        self.assertNotIn("yolov8n", shown)
        self.assertNotIn("model_artifact_missing", shown)
        self.assertTrue(shown)


if __name__ == "__main__":
    unittest.main()
