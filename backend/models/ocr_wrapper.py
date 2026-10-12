"""OCR text detection wrapper with inference and gradient-enabled modes.

Uses a lightweight DBNet-inspired architecture (ResNet18 + FPN + differentiable
binarization head) that predicts text region probability maps.
Fully differentiable for adversarial attacks against OCR systems.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import List, Dict, Tuple

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from backend.config import MODELS_DIR
from backend.core.device import get_device
from backend.models.errors import ModelCapabilityUnavailable

logger = logging.getLogger(__name__)

OCR_INPUT_SIZE = 640

# ImageNet normalization (standard for ResNet-based models)
OCR_MEAN = torch.tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1)
OCR_STD = torch.tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1)


class DBNetDetector(nn.Module):
    """Lightweight text detector inspired by DBNet (Differentiable Binarization).

    Uses ResNet18 backbone with a simple FPN and differentiable binarization
    head to produce text probability maps. The key insight is that the
    binarization step is made differentiable via an approximate sigmoid,
    allowing gradient-based adversarial attacks.

    Architecture:
        ResNet18 backbone → FPN (multi-scale fusion) → probability head
    Output: probability map (B, 1, H/4, W/4) where each pixel indicates
            the likelihood of being part of a text region.
    """

    def __init__(self):
        super().__init__()
        import torchvision.models as models

        backbone = models.resnet18(weights=None)

        # Extract feature layers at different scales
        self.layer0 = nn.Sequential(
            backbone.conv1, backbone.bn1, backbone.relu, backbone.maxpool
        )
        self.layer1 = backbone.layer1  # stride 4, 64 channels
        self.layer2 = backbone.layer2  # stride 8, 128 channels
        self.layer3 = backbone.layer3  # stride 16, 256 channels
        self.layer4 = backbone.layer4  # stride 32, 512 channels

        # FPN: reduce all to 64 channels
        inner_channels = 64
        self.reduce4 = nn.Conv2d(512, inner_channels, 1)
        self.reduce3 = nn.Conv2d(256, inner_channels, 1)
        self.reduce2 = nn.Conv2d(128, inner_channels, 1)
        self.reduce1 = nn.Conv2d(64, inner_channels, 1)

        # Smooth after upsampling
        self.smooth4 = nn.Conv2d(inner_channels, inner_channels, 3, padding=1)
        self.smooth3 = nn.Conv2d(inner_channels, inner_channels, 3, padding=1)
        self.smooth2 = nn.Conv2d(inner_channels, inner_channels, 3, padding=1)
        self.smooth1 = nn.Conv2d(inner_channels, inner_channels, 3, padding=1)

        # Probability map head (concatenated FPN features → 1 channel)
        self.prob_head = nn.Sequential(
            nn.Conv2d(inner_channels * 4, inner_channels, 3, padding=1),
            nn.BatchNorm2d(inner_channels),
            nn.ReLU(inplace=True),
            nn.Conv2d(inner_channels, 1, 1),
            nn.Sigmoid(),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """Forward pass.

        Args:
            x: (B, 3, H, W) normalized tensor.

        Returns:
            (B, 1, H/4, W/4) probability map for text regions.
        """
        # Backbone features
        c1 = self.layer0(x)    # stride 4
        c2 = self.layer1(c1)   # stride 4
        c3 = self.layer2(c2)   # stride 8
        c4 = self.layer3(c3)   # stride 16
        c5 = self.layer4(c4)   # stride 32

        # FPN top-down
        p5 = self.smooth4(self.reduce4(c5))
        p4 = self.smooth3(self.reduce3(c4) + F.interpolate(
            p5, size=c4.shape[2:], mode="bilinear", align_corners=False
        ))
        p3 = self.smooth2(self.reduce2(c3) + F.interpolate(
            p4, size=c3.shape[2:], mode="bilinear", align_corners=False
        ))
        p2 = self.smooth1(self.reduce1(c2) + F.interpolate(
            p3, size=c2.shape[2:], mode="bilinear", align_corners=False
        ))

        # Upsample all to p2 resolution (stride 4)
        target_size = p2.shape[2:]
        fused = torch.cat([
            p2,
            F.interpolate(p3, size=target_size, mode="bilinear", align_corners=False),
            F.interpolate(p4, size=target_size, mode="bilinear", align_corners=False),
            F.interpolate(p5, size=target_size, mode="bilinear", align_corners=False),
        ], dim=1)

        # Probability map
        prob_map = self.prob_head(fused)
        return prob_map


# Singleton
_ocr_model = None


def _first_existing(*paths: Path) -> Path | None:
    return next((path for path in paths if path.is_file()), None)


def get_ocr_model() -> DBNetDetector:
    """Get or load the OCR text detector model (singleton)."""
    global _ocr_model
    if _ocr_model is None:
        try:
            weights_path = _first_existing(
                MODELS_DIR / "ocr/dbnet_resnet18.pt",
                MODELS_DIR / "dbnet_resnet18.pt",
            )
            if weights_path is None:
                raise ModelCapabilityUnavailable(("ocr_processor",))
            device = get_device()
            logger.info(f"Loading OCR text detector (DBNet/ResNet18) on {device}")
            model = DBNetDetector()
            logger.info(f"Loading OCR fine-tuned weights from {weights_path}")
            state_dict = torch.load(
                weights_path, map_location=device, weights_only=True
            )
            model.load_state_dict(state_dict, strict=True)
            model.to(device)
            model.eval()
        except ModelCapabilityUnavailable:
            raise
        except Exception:
            logger.exception("OCR task model loading failed")
            raise ModelCapabilityUnavailable(("ocr_processor",)) from None
        _ocr_model = model
        logger.info("OCR text detector loaded")

    return _ocr_model


def unload_ocr_model():
    """Free OCR model memory."""
    global _ocr_model
    _ocr_model = None


def ocr_forward_with_grad(img_tensor: torch.Tensor) -> torch.Tensor:
    """Forward pass through OCR detector preserving gradients.

    Args:
        img_tensor: (B, 3, H, W) normalized tensor with requires_grad=True.

    Returns:
        (B, 1, H/4, W/4) probability map for text regions.
    """
    model = get_ocr_model()

    with torch.enable_grad():
        prob_map = model(img_tensor)

    return prob_map


def compute_ocr_suppression_loss(prob_map: torch.Tensor) -> torch.Tensor:
    """Compute loss to suppress text detection (push toward no-text).

    Minimizes the probability of text being detected anywhere in the image.
    Uses a combination of mean suppression and max suppression to handle
    both distributed and concentrated text regions.

    Args:
        prob_map: (B, 1, H/4, W/4) from ocr_forward_with_grad.

    Returns:
        Scalar loss (minimize to reduce text detection confidence).
    """
    # Mean loss: suppress average text confidence
    mean_loss = prob_map.mean()

    # Max loss: suppress the most confident text regions
    max_loss = prob_map.view(prob_map.size(0), -1).max(dim=1)[0].mean()

    # Combined: 60% mean (broad suppression) + 40% max (targeted suppression)
    loss = 0.6 * mean_loss + 0.4 * max_loss

    return loss


def compute_ocr_feature_loss(
    perturbed_features: torch.Tensor,
    original_features: torch.Tensor,
) -> torch.Tensor:
    """Feature-level OCR suppression loss.

    Pushes the perturbed image's deep features away from the original's
    text-discriminative features, making text regions appear different to
    any text detection model that uses similar backbone features.

    Args:
        perturbed_features: (B, C) feature vectors from perturbed images.
        original_features: (B, C) feature vectors from original images.

    Returns:
        Scalar loss (minimize to push features apart).
    """
    # Cosine similarity — we want to DECREASE it
    cos_sim = F.cosine_similarity(perturbed_features, original_features, dim=-1)
    return cos_sim.mean()


def ocr_extract_features(img_tensor: torch.Tensor) -> torch.Tensor:
    """Extract deep features (backbone output) from OCR model.

    Useful for feature-level attacks that generalize across text detectors.

    Args:
        img_tensor: (B, 3, H, W) normalized tensor.

    Returns:
        (B, 512) feature vectors (ResNet18 last layer output).
    """
    model = get_ocr_model()

    with torch.enable_grad():
        c1 = model.layer0(img_tensor)
        c2 = model.layer1(c1)
        c3 = model.layer2(c2)
        c4 = model.layer3(c3)
        c5 = model.layer4(c4)
        pooled = F.adaptive_avg_pool2d(c5, (1, 1))
        return pooled.view(pooled.size(0), -1)
