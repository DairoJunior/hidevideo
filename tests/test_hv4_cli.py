import unittest
from argparse import Namespace

from cli import build_config


class HV4CliTests(unittest.TestCase):
    def test_build_config_maps_hv4_fields(self):
        values = {
            "hide_mode": "hide_video_4",
            "hv4_target_text": "receitas",
            "hv4_language": "pt",
            "hv4_model": "tiny",
            "hv4_epsilon": 0.01,
            "hv4_steps": 150,
        }
        defaults = {
            "target_model": "both",
            "method": "pgd",
            "quality": "standard",
            "eps": 4,
            "clip_target": "an empty room",
            "yolo_mode": "suppress",
            "lambda_yolo": 0.5,
            "lambda_clip": 0.5,
            "batch_size": 8,
            "lambda_ocr": 1.0,
            "ocr_feature_weight": 0.5,
            "uap_mode": False,
            "uap_sample_size": 16,
            "uap_epochs": 1,
            "ensemble": False,
            "ensemble_models": [],
            "compression_robust": False,
            "hash_attack": False,
            "lambda_hash": 0.3,
            "embedding_diversity": False,
            "lambda_diversity": 0.3,
            "audio_perturb": False,
            "audio_intensity": 0.5,
            "audio_mode": "combined",
            "lsb_mode": "cloak",
            "lsb_intensity": 80,
            "lsb_bits": 1,
        }

        config = build_config(Namespace(**(defaults | values)))

        self.assertEqual(config["hv4_target_text"], "receitas")
        self.assertEqual(config["hv4_language"], "pt")
        self.assertEqual(config["hv4_model"], "tiny")
        self.assertEqual(config["hv4_epsilon"], 0.01)
        self.assertEqual(config["hv4_steps"], 150)


if __name__ == "__main__":
    unittest.main()
