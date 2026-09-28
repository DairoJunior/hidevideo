import unittest

import numpy as np

from backend.attacks.hv5_attack import HV5Attack, build_hv5_attack_config


class _FakeAttack:
    def __init__(self, delta):
        self.delta = delta

    def perturb_frames(self, frames):
        return [frame + self.delta for frame in frames]

    def close(self):
        self.closed = True


class HV5AttackTests(unittest.TestCase):
    def test_maps_diversity_to_conservative_weight(self):
        mapped = build_hv5_attack_config(
            {
                "hv5_diversity_intensity": 0.6,
                "hv5_ensemble_enabled": True,
                "hv5_ensemble_profile": "light",
                "hv5_compression_robust": True,
                "hv5_compression_quality_min": 65,
                "hv5_compression_quality_max": 90,
            }
        )

        self.assertEqual(mapped["lambda_diversity"], 0.3)
        self.assertEqual(mapped["ensemble_models"], ["yolov8n", "ViT-B/32"])
        self.assertEqual(mapped["compression_quality_range"], (65, 90))
        self.assertFalse(mapped["nsfw_attack"])
        self.assertTrue(mapped["retain_ensemble_models"])

    def test_balanced_profile_is_server_owned(self):
        mapped = build_hv5_attack_config(
            {
                "hv5_ensemble_enabled": True,
                "hv5_ensemble_profile": "balanced",
            }
        )

        self.assertEqual(
            mapped["ensemble_models"],
            ["yolov8n", "ViT-B/32", "resnet50"],
        )

    def test_legacy_attack_knobs_cannot_change_hv5_server_defaults(self):
        mapped = build_hv5_attack_config({
            "clip_target_text": "attacker-controlled",
            "eps": 32 / 255,
            "lambda_yolo": 1.0,
            "lambda_clip": 0.0,
        })

        self.assertEqual(mapped["target_text"], "an empty room")
        self.assertEqual(mapped["eps"], 4 / 255)
        self.assertEqual(mapped["lambda_yolo"], 0.5)
        self.assertEqual(mapped["lambda_clip"], 0.5)

    def test_applies_visual_layer_between_adversarial_and_lsb(self):
        adversarial = _FakeAttack(1)
        attack = HV5Attack(adversarial, _FakeAttack(2))

        result = attack.perturb_frames(
            [np.zeros((2, 2, 3), dtype=np.uint8)],
            intermediate_transform=lambda frame: frame * 10,
        )

        self.assertTrue((result[0] == 12).all())

        attack.close()
        self.assertTrue(adversarial.closed)


if __name__ == "__main__":
    unittest.main()
