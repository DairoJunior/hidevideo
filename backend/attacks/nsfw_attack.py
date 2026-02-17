"""NSFW-specific adversarial attack.

Generates perturbations that suppress NSFW classification, making
content appear 'safe' to NSFW/content-moderation classifiers.

Uses both logit-level suppression (push toward 'safe' class) and
feature-level divergence (push deep features away from original).
"""

import logging
from typing import List

import cv2
import numpy as np
import torch
import torch.nn.functional as F

from backend.attacks.fgsm import FGSM
from backend.attacks.pgd import PGD
from backend.attacks.frame_utils import frames_to_tensor, tensor_to_frames
from backend.config import CLIP_INPUT_SIZE
from backend.core.device import get_device, empty_cache
from backend.models.nsfw_wrapper import (
    NSFW_INPUT_SIZE,
    NSFW_MEAN,
    NSFW_STD,
    nsfw_forward_with_grad,
    compute_nsfw_suppression_loss,
    nsfw_extract_features,
    compute_nsfw_feature_loss,
)

logger = logging.getLogger(__name__)


class NSFWAttack:
    """Adversarial attack against NSFW/content-moderation classifiers.

    Combines two loss signals:
    1. Logit suppression: push classifier output toward 'safe'
    2. Feature divergence: push deep features away from originals
    """

    def __init__(
        self,
        eps: float = 4 / 255,
        alpha: float = 1 / 255,
        steps: int = 20,
        method: str = "pgd",
        feature_weight: float = 0.5,
        device: torch.device = None,
    ):
        """Initialize NSFW attack.

        Args:
            eps: Maximum perturbation magnitude (L-inf).
            alpha: Step size for PGD.
            steps: Number of PGD steps.
            method: 'pgd' or 'fgsm'.
            feature_weight: Weight for feature-level loss (0-1).
                           0 = logit-only, 1 = feature-only, 0.5 = balanced.
            device: Target device.
        """
        self.eps = eps
        self.feature_weight = feature_weight

        if device is None:
            device = get_device()
        self.device = device

        if method == "pgd":
            self.attack = PGD(eps=eps, alpha=alpha, steps=steps, device=device)
        else:
            self.attack = FGSM(eps=eps, device=device)

    def _create_loss_fn(self, original_features: torch.Tensor = None):
        """Create loss function for the attack.

        Args:
            original_features: (B, C) features from original images for
                              feature-level divergence loss.

        Returns:
            Callable loss function.
        """
        feature_weight = self.feature_weight

        def loss_fn(images, **kwargs):
            # Logit-level: suppress NSFW prediction
            logits = nsfw_forward_with_grad(images)
            logit_loss = compute_nsfw_suppression_loss(logits)

            if original_features is not None and feature_weight > 0:
                # Feature-level: push features away from original
                perturbed_features = nsfw_extract_features(images)
                feature_loss = compute_nsfw_feature_loss(
                    perturbed_features, original_features
                )
                total_loss = (1 - feature_weight) * logit_loss + feature_weight * feature_loss
            else:
                total_loss = logit_loss

            return total_loss

        return loss_fn

    def perturb_frames(self, frames_bgr: List[np.ndarray]) -> List[np.ndarray]:
        """Apply NSFW adversarial perturbation to frames.

        Args:
            frames_bgr: List of (H, W, 3) BGR uint8 frames.

        Returns:
            List of perturbed BGR uint8 frames.
        """
        if not frames_bgr:
            return []

        orig_h, orig_w = frames_bgr[0].shape[:2]
        mean = NSFW_MEAN.to(self.device)
        std = NSFW_STD.to(self.device)

        # Resize to model input size
        batch_tensors = []
        for frame in frames_bgr:
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            resized = cv2.resize(rgb, (NSFW_INPUT_SIZE, NSFW_INPUT_SIZE))
            t = torch.from_numpy(resized).permute(2, 0, 1).float() / 255.0
            batch_tensors.append(t)

        batch_raw = torch.stack(batch_tensors).to(self.device)
        batch_normalized = (batch_raw - mean) / std

        # Get original features for feature-level loss
        with torch.no_grad():
            original_features = nsfw_extract_features(batch_normalized)
            original_features = original_features.detach()

        loss_fn = self._create_loss_fn(original_features)

        perturbed_normalized = self.attack.perturb(batch_normalized, loss_fn=loss_fn)

        # Delta in pixel space
        perturbed_raw = perturbed_normalized * std + mean
        delta = torch.clamp(perturbed_raw - batch_raw, -self.eps, self.eps)

        # Upscale and apply to originals
        delta_upscaled = F.interpolate(
            delta, size=(orig_h, orig_w), mode="bilinear", align_corners=False
        )

        original = frames_to_tensor(frames_bgr, self.device)
        perturbed = torch.clamp(original + delta_upscaled, 0.0, 1.0)
        result = tensor_to_frames(perturbed)

        empty_cache()
        return result
