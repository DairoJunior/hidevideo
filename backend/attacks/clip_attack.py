"""CLIP-specific adversarial attacks."""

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
from backend.models.clip_wrapper import (
    clip_forward_with_grad,
    compute_clip_targeted_loss,
    encode_target_text,
)

logger = logging.getLogger(__name__)

CLIP_MEAN = torch.tensor([0.48145466, 0.4578275, 0.40821073]).view(1, 3, 1, 1)
CLIP_STD = torch.tensor([0.26862954, 0.26130258, 0.27577711]).view(1, 3, 1, 1)


class CLIPAttack:
    """Adversarial attack against CLIP semantic classification."""

    def __init__(
        self,
        target_text: str,
        original_text: str = None,
        eps: float = 4 / 255,
        alpha: float = 1 / 255,
        steps: int = 20,
        method: str = "pgd",
        device: torch.device = None,
    ):
        self.eps = eps

        if device is None:
            device = get_device()
        self.device = device

        self.target_features = encode_target_text(target_text)
        self.original_features = (
            encode_target_text(original_text) if original_text else None
        )

        if method == "pgd":
            self.attack = PGD(eps=eps, alpha=alpha, steps=steps, device=device)
        else:
            self.attack = FGSM(eps=eps, device=device)

    def _create_loss_fn(self):
        target_features = self.target_features
        original_features = self.original_features

        def loss_fn(images, **kwargs):
            image_features = clip_forward_with_grad(images)
            return compute_clip_targeted_loss(
                image_features, target_features, original_features
            )

        return loss_fn

    def perturb_frames(self, frames_bgr: List[np.ndarray]) -> List[np.ndarray]:
        if not frames_bgr:
            return []

        orig_h, orig_w = frames_bgr[0].shape[:2]
        loss_fn = self._create_loss_fn()

        mean = CLIP_MEAN.to(self.device)
        std = CLIP_STD.to(self.device)

        # Resize to 224x224
        batch_tensors = []
        for frame in frames_bgr:
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            resized = cv2.resize(rgb, (CLIP_INPUT_SIZE, CLIP_INPUT_SIZE))
            t = torch.from_numpy(resized).permute(2, 0, 1).float() / 255.0
            batch_tensors.append(t)

        batch_raw = torch.stack(batch_tensors).to(self.device)
        batch_normalized = (batch_raw - mean) / std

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
