"""CRAFT OCR text detector with strict local, gradient-enabled loading."""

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


class CRAFTTextDetector(nn.Module):
    """Adapter around EasyOCR's trained CRAFT detector."""

    def __init__(self, craft: nn.Module):
        super().__init__()
        self.craft = craft

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        logits, _features = self.craft(x)
        return torch.sigmoid(logits[..., 0]).unsqueeze(1)

    def extract_features(self, x: torch.Tensor) -> torch.Tensor:
        _logits, features = self.craft(x)
        return F.adaptive_avg_pool2d(features, (1, 1)).flatten(1)


# Compatibility name kept for imports from older jobs.
DBNetDetector = CRAFTTextDetector


def _load_craft_detector(
    weights_path: Path, device: torch.device,
) -> CRAFTTextDetector:
    from easyocr.craft import CRAFT

    craft = CRAFT(pretrained=False, freeze=False)
    state_dict = torch.load(weights_path, map_location=device, weights_only=True)
    if state_dict and next(iter(state_dict)).startswith("module."):
        state_dict = {key[7:]: value for key, value in state_dict.items()}
    craft.load_state_dict(state_dict, strict=True)
    model = CRAFTTextDetector(craft)
    model.to(device)
    model.eval()
    return model


# Singleton
_ocr_model = None


def _first_existing(*paths: Path) -> Path | None:
    return next((path for path in paths if path.is_file()), None)


def get_ocr_model() -> CRAFTTextDetector:
    """Get or load the OCR text detector model (singleton)."""
    global _ocr_model
    if _ocr_model is None:
        try:
            weights_path = _first_existing(MODELS_DIR / "ocr/craft_mlt_25k.pth")
            if weights_path is None:
                raise ModelCapabilityUnavailable(("ocr_processor",))
            device = get_device()
            logger.info("Loading trained CRAFT OCR detector on %s", device)
            model = _load_craft_detector(weights_path, device)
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
        (B, 32) pooled CRAFT feature vectors.
    """
    model = get_ocr_model()

    with torch.enable_grad():
        return model.extract_features(img_tensor)
