"""Composition and server-owned configuration for Hide Video 5."""

from typing import Dict, List

import numpy as np

from backend.attacks.combined_attack import CombinedAttack
from backend.attacks.lsb_attack import LSBAttack


_ENSEMBLE_PROFILES = {
    "light": ["yolov8n", "ViT-B/32"],
    "balanced": ["yolov8n", "ViT-B/32", "resnet50"],
}
_SERVER_TARGET_TEXT = "an empty room"
_SERVER_EPSILON = 4 / 255
_SERVER_LAMBDA_YOLO = 0.5
_SERVER_LAMBDA_CLIP = 0.5


def build_hv5_attack_config(config: Dict) -> Dict:
    """Map bounded public HV5 controls to private attack parameters."""
    profile = config.get("hv5_ensemble_profile", "balanced")
    if profile not in _ENSEMBLE_PROFILES:
        raise ValueError("Invalid HV5 ensemble profile")

    diversity = float(config.get("hv5_diversity_intensity", 0.3))
    if not 0.0 <= diversity <= 0.6:
        raise ValueError("Invalid HV5 diversity intensity")

    quality_min = int(config.get("hv5_compression_quality_min", 65))
    quality_max = int(config.get("hv5_compression_quality_max", 90))
    if not (40 <= quality_min <= quality_max <= 95):
        raise ValueError("Invalid HV5 compression quality range")

    ensemble_enabled = bool(config.get("hv5_ensemble_enabled", True))
    return {
        "target_text": _SERVER_TARGET_TEXT,
        "original_text": None,
        "eps": _SERVER_EPSILON,
        "alpha": 1 / 255,
        "steps": 10,
        "lambda_yolo": _SERVER_LAMBDA_YOLO,
        "lambda_clip": _SERVER_LAMBDA_CLIP,
        "ensemble_models": list(_ENSEMBLE_PROFILES[profile]) if ensemble_enabled else None,
        "retain_ensemble_models": ensemble_enabled,
        "compression_robust": bool(config.get("hv5_compression_robust", True)),
        "compression_quality_range": (quality_min, quality_max),
        "embedding_diversity": True,
        # Public range [0, .6] intentionally maps to the conservative internal
        # range [0, .3].
        "lambda_diversity": diversity * 0.5,
        # HV5 screens content before transformation and must never use the
        # legacy classifier-suppression gradient.
        "nsfw_attack": False,
    }


class HV5Attack:
    """Apply the model-based stage first and the pixel-level LSB stage last."""

    def __init__(self, adversarial_attack, lsb_attack):
        self.adversarial_attack = adversarial_attack
        self.lsb_attack = lsb_attack

    def perturb_frames(
        self, frames_bgr: List[np.ndarray], intermediate_transform=None
    ) -> List[np.ndarray]:
        protected = self.adversarial_attack.perturb_frames(frames_bgr)
        if intermediate_transform is not None:
            protected = [intermediate_transform(frame) for frame in protected]
        return self.lsb_attack.perturb_frames(protected)

    def close(self) -> None:
        """Release resources owned by the isolated adversarial stage."""
        close = getattr(self.adversarial_attack, "close", None)
        if callable(close):
            close()


def create_hv5_attack(config: Dict) -> HV5Attack:
    """Instantiate HV5 from validated request configuration."""
    adversarial = CombinedAttack(**build_hv5_attack_config(config))
    lsb = LSBAttack(
        mode=config.get("lsb_mode", "cloak"),
        intensity=float(config.get("lsb_intensity", 0.8)),
        affect_bits=int(config.get("lsb_affect_bits", 1)),
    )
    return HV5Attack(adversarial, lsb)
