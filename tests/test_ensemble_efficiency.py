import unittest
from unittest.mock import patch

import torch


class EnsembleEfficiencyTests(unittest.TestCase):
    def tearDown(self):
        from backend.models.ensemble_registry import unload_all_ensemble_models

        unload_all_ensemble_models()

    def test_default_clip_ensemble_reuses_shared_model_instance(self):
        from backend.models.ensemble_registry import load_ensemble_model

        shared_model = object()
        with patch(
            "backend.models.model_cache.get_clip_model",
            return_value=(shared_model, object()),
        ), patch("clip.load") as direct_load:
            loaded = load_ensemble_model("ViT-B/32")

        self.assertIs(loaded, shared_model)
        direct_load.assert_not_called()

    def test_ensemble_applies_yolo_and_clip_family_weights(self):
        from backend.attacks.ensemble_gradient import compute_ensemble_gradient

        yolo = torch.tensor([[[[1.0]], [[0.0]], [[0.0]]]])
        clip = torch.tensor([[[[0.0]], [[1.0]], [[0.0]]]])

        def gradient_for_model(**kwargs):
            return yolo if kwargs["model_type"] == "yolo" else clip

        with patch(
            "backend.attacks.ensemble_gradient._compute_single_model_gradient",
            side_effect=gradient_for_model,
        ):
            result = compute_ensemble_gradient(
                images_01=torch.zeros_like(yolo),
                model_names=["yolov8n", "ViT-B/32"],
                device=torch.device("cpu"),
                yolo_weight=0.8,
                clip_weight=0.2,
            )

        expected = torch.tensor([[[[0.8]], [[0.2]], [[0.0]]]])
        torch.testing.assert_close(result, expected)

    def test_zero_weight_family_is_not_executed(self):
        from backend.attacks.ensemble_gradient import compute_ensemble_gradient

        clip = torch.tensor([[[[0.0]], [[1.0]], [[0.0]]]])

        executed_types = []

        def gradient_for_model(**kwargs):
            executed_types.append(kwargs["model_type"])
            return clip

        with patch(
            "backend.attacks.ensemble_gradient._compute_single_model_gradient",
            side_effect=gradient_for_model,
        ):
            result = compute_ensemble_gradient(
                images_01=torch.zeros_like(clip),
                model_names=["yolov8n", "ViT-B/32"],
                device=torch.device("cpu"),
                yolo_weight=0.0,
                clip_weight=1.0,
            )

        torch.testing.assert_close(result, clip)
        self.assertEqual(executed_types, ["clip"])


if __name__ == "__main__":
    unittest.main()
