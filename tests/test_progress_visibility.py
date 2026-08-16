import unittest

from backend.auth.labels import progress_for_user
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


if __name__ == "__main__":
    unittest.main()
