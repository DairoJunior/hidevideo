"""YOLO-specific adversarial attacks."""

import logging
from typing import List

import cv2
import numpy as np
import torch
import torch.nn.functional as F

from backend.attacks.fgsm import FGSM
from backend.attacks.pgd import PGD
from backend.attacks.frame_utils import frames_to_tensor, tensor_to_frames
from backend.config import YOLO_INPUT_SIZE
from backend.core.device import get_device, empty_cache
from backend.models.yolo_wrapper import (
    yolo_forward_with_grad,
    compute_yolo_suppression_loss,
    compute_yolo_misclass_loss,
)

logger = logging.getLogger(__name__)


class YOLOAttack:
    """Adversarial attack against YOLO object detection."""

    def __init__(
        self,
        eps: float = 4 / 255,
        alpha: float = 1 / 255,
        steps: int = 10,
        method: str = "pgd",
        attack_mode: str = "suppress",
        target_class: int = None,
        device: torch.device = None,
    ):
        self.eps = eps
        self.attack_mode = attack_mode
        self.target_class = target_class

        if device is None:
            device = get_device()
        self.device = device

        if method == "pgd":
            self.attack = PGD(eps=eps, alpha=alpha, steps=steps, device=device)
        else:
            self.attack = FGSM(eps=eps, device=device)

    def _create_loss_fn(self):
        attack_mode = self.attack_mode
        target_class = self.target_class

        def loss_fn(images, **kwargs):
            raw_outputs = yolo_forward_with_grad(images)
            if attack_mode == "suppress":
                return compute_yolo_suppression_loss(raw_outputs)
            elif attack_mode == "misclassify" and target_class is not None:
                return compute_yolo_misclass_loss(raw_outputs, target_class)
            else:
                return compute_yolo_suppression_loss(raw_outputs)

        return loss_fn

    def perturb_frames(self, frames_bgr: List[np.ndarray]) -> List[np.ndarray]:
        if not frames_bgr:
            return []

        orig_h, orig_w = frames_bgr[0].shape[:2]
        loss_fn = self._create_loss_fn()

        # Preprocess: resize to 640x640
        batch_tensors = []
        for frame in frames_bgr:
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            resized = cv2.resize(rgb, (YOLO_INPUT_SIZE, YOLO_INPUT_SIZE))
            t = torch.from_numpy(resized).permute(2, 0, 1).float() / 255.0
            batch_tensors.append(t)

        batch = torch.stack(batch_tensors).to(self.device)
        perturbed_batch = self.attack.perturb(batch, loss_fn=loss_fn)

        # Compute delta at model size, upscale, apply to originals
        delta = perturbed_batch - batch
        delta_upscaled = F.interpolate(
            delta, size=(orig_h, orig_w), mode="bilinear", align_corners=False
        )

        original = frames_to_tensor(frames_bgr, self.device)
        perturbed = torch.clamp(original + delta_upscaled, 0.0, 1.0)
        result = tensor_to_frames(perturbed)

        empty_cache()
        return result
