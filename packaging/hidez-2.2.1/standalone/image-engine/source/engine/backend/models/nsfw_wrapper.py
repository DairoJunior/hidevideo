"""NSFW classifier wrapper with inference and gradient-enabled modes.

Uses a lightweight ResNet-based NSFW classifier that predicts NSFW probability.
The model is small (~23MB) and fully differentiable for adversarial attacks.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import List, Dict

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from backend.config import MODELS_DIR
from backend.core.device import get_device
from backend.models.errors import ModelCapabilityUnavailable

logger = logging.getLogger(__name__)

NSFW_INPUT_SIZE = 224

# Normalization declared by Falconsai/nsfw_image_detection.
NSFW_MEAN = torch.tensor([0.5, 0.5, 0.5]).view(1, 3, 1, 1)
NSFW_STD = torch.tensor([0.5, 0.5, 0.5]).view(1, 3, 1, 1)

# NSFW class labels (binary: safe vs nsfw)
NSFW_LABELS = ["safe", "nsfw"]


class ContentScreeningUnavailable(RuntimeError):
    """Raised when defensive screening lacks verified task-specific weights."""


class NSFWClassifier(nn.Module):
    """Lightweight NSFW classifier based on MobileNetV2.

    Binary classification: safe (0) vs nsfw (1).
    Uses MobileNetV2 backbone for speed + small size.
    Requires complete trained task weights loaded by get_nsfw_model().
    """

    def __init__(self):
        super().__init__()
        import torchvision.models as models

        # Use MobileNetV2 as backbone (lightweight, ~3.4M params)
        backbone = models.mobilenet_v2(weights=None)

        # Keep feature extractor
        self.features = backbone.features

        # Replace classifier head for binary NSFW detection
        self.classifier = nn.Sequential(
            nn.Dropout(0.2),
            nn.Linear(backbone.last_channel, 2),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """Forward pass.

        Args:
            x: (B, 3, 224, 224) normalized tensor.

        Returns:
            (B, 2) logits [safe, nsfw].
        """
        features = self.features(x)
        pooled = F.adaptive_avg_pool2d(features, (1, 1))
        pooled = pooled.view(pooled.size(0), -1)
        return self.classifier(pooled)


class NSFWViTClassifier(nn.Module):
    """Local-only adapter around the trained Falconsai ViT classifier."""

    def __init__(self, model: nn.Module):
        super().__init__()
        self.model = model

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.model(pixel_values=x).logits

    def extract_features(self, x: torch.Tensor) -> torch.Tensor:
        output = self.model.vit(pixel_values=x)
        return output.last_hidden_state[:, 0]


def _load_nsfw_vit(
    model_root: Path, device: torch.device,
) -> NSFWViTClassifier:
    from transformers import AutoModelForImageClassification

    transformer = AutoModelForImageClassification.from_pretrained(
        str(model_root), local_files_only=True,
    )
    model = NSFWViTClassifier(transformer)
    model.to(device)
    model.eval()
    return model


# Singleton
_nsfw_model = None
_strict_nsfw_net = None
_strict_nsfw_lock = threading.Lock()


def _first_existing(*paths: Path) -> Path | None:
    return next((path for path in paths if path.is_file()), None)


def get_nsfw_model() -> NSFWViTClassifier:
    """Get or load the NSFW classifier model (singleton)."""
    global _nsfw_model
    if _nsfw_model is None:
        try:
            model_root = MODELS_DIR / "nsfw/falconsai-vit"
            required = (
                model_root / "config.json",
                model_root / "preprocessor_config.json",
                model_root / "model.safetensors",
            )
            if not all(path.is_file() for path in required):
                raise ModelCapabilityUnavailable(("content_classifier_processor",))
            device = get_device()
            logger.info("Loading trained local NSFW ViT on %s", device)
            model = _load_nsfw_vit(model_root, device)
        except ModelCapabilityUnavailable:
            raise
        except Exception:
            logger.exception("NSFW task model loading failed")
            raise ModelCapabilityUnavailable(("content_classifier_processor",)) from None
        _nsfw_model = model
        logger.info("NSFW classifier loaded")

    return _nsfw_model


def unload_nsfw_model():
    """Free NSFW model memory."""
    global _nsfw_model
    _nsfw_model = None


def nsfw_forward_with_grad(img_tensor: torch.Tensor) -> torch.Tensor:
    """Forward pass through NSFW classifier preserving gradients.

    Args:
        img_tensor: (B, 3, 224, 224) normalized tensor with requires_grad=True.

    Returns:
        (B, 2) logits [safe, nsfw].
    """
    model = get_nsfw_model()

    with torch.enable_grad():
        logits = model(img_tensor)

    return logits


def compute_nsfw_suppression_loss(logits: torch.Tensor) -> torch.Tensor:
    """Compute loss to suppress NSFW prediction (push toward 'safe').

    Minimizes NSFW probability and maximizes safe probability.

    Args:
        logits: (B, 2) from nsfw_forward_with_grad. Column 0 = safe, 1 = nsfw.

    Returns:
        Scalar loss (minimize to reduce NSFW confidence).
    """
    probs = F.softmax(logits, dim=-1)
    nsfw_prob = probs[:, 1]  # NSFW probability
    safe_prob = probs[:, 0]  # Safe probability

    # Maximize safe, minimize NSFW
    loss = nsfw_prob.mean() - safe_prob.mean()

    return loss


def compute_nsfw_feature_loss(
    perturbed_features: torch.Tensor,
    original_features: torch.Tensor,
) -> torch.Tensor:
    """Feature-level NSFW suppression loss.

    Pushes the perturbed image's deep features away from the original's
    NSFW-discriminative features, making the image appear different to
    any content classifier that uses similar features.

    Args:
        perturbed_features: (B, C) feature vectors from perturbed images.
        original_features: (B, C) feature vectors from original images.

    Returns:
        Scalar loss (minimize to push features apart).
    """
    # Cosine similarity — we want to DECREASE it
    cos_sim = F.cosine_similarity(perturbed_features, original_features, dim=-1)
    return cos_sim.mean()


def nsfw_extract_features(img_tensor: torch.Tensor) -> torch.Tensor:
    """Extract deep features (before classifier head) from NSFW model.

    Useful for feature-level attacks that generalize across classifiers.

    Args:
        img_tensor: (B, 3, 224, 224) normalized tensor.

    Returns:
        (B, 1280) feature vectors (MobileNetV2 last channel).
    """
    model = get_nsfw_model()

    with torch.enable_grad():
        if hasattr(model, "extract_features"):
            return model.extract_features(img_tensor)
        features = model.features(img_tensor)
        pooled = F.adaptive_avg_pool2d(features, (1, 1))
        return pooled.view(pooled.size(0), -1)


def nsfw_classify(
    frames: List[np.ndarray],
) -> List[Dict]:
    """Run NSFW classification on a list of BGR frames.

    Args:
        frames: List of (H, W, 3) BGR numpy arrays.

    Returns:
        List of dicts with 'safe_score', 'nsfw_score', 'label'.
    """
    device = get_device()
    model = get_nsfw_model()
    mean = NSFW_MEAN.to(device)
    std = NSFW_STD.to(device)

    tensors = []
    for frame_bgr in frames:
        frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        resized = cv2.resize(frame_rgb, (NSFW_INPUT_SIZE, NSFW_INPUT_SIZE))
        tensor = torch.from_numpy(resized).permute(2, 0, 1).float() / 255.0
        tensors.append(tensor)

    batch = torch.stack(tensors).to(device)
    batch_norm = (batch - mean) / std

    with torch.no_grad():
        logits = model(batch_norm)
        probs = F.softmax(logits, dim=-1).cpu().numpy()

    outputs = []
    for i in range(len(frames)):
        safe_score = float(probs[i, 0])
        nsfw_score = float(probs[i, 1])
        label = "nsfw" if nsfw_score > safe_score else "safe"
        outputs.append({
            "safe_score": safe_score,
            "nsfw_score": nsfw_score,
            "label": label,
        })

    return outputs


def nsfw_classify_strict(frames: List[np.ndarray]) -> List[Dict]:
    """Classify with the immutable Yahoo Open NSFW safety artifacts only."""
    global _strict_nsfw_net
    model_root = MODELS_DIR / "open_nsfw"
    definition_path = model_root / "deploy.prototxt"
    weights_path = model_root / "resnet_50_1by2_nsfw.caffemodel"
    if not definition_path.is_file() or not weights_path.is_file():
        raise ContentScreeningUnavailable("content_screening_unavailable")
    if not frames:
        return []

    with _strict_nsfw_lock:
        if _strict_nsfw_net is None:
            try:
                _strict_nsfw_net = cv2.dnn.readNet(
                    str(weights_path), str(definition_path)
                )
            except (AttributeError, cv2.error) as exc:
                raise ContentScreeningUnavailable(
                    "content_screening_unavailable"
                ) from exc

        outputs = []
        for frame_bgr in frames:
            resized = cv2.resize(frame_bgr, (256, 256), interpolation=cv2.INTER_LINEAR)
            offset = (256 - NSFW_INPUT_SIZE) // 2
            cropped = resized[
                offset:offset + NSFW_INPUT_SIZE,
                offset:offset + NSFW_INPUT_SIZE,
            ]
            blob = cv2.dnn.blobFromImage(
                cropped,
                scalefactor=1.0,
                size=(NSFW_INPUT_SIZE, NSFW_INPUT_SIZE),
                mean=(104.0, 117.0, 123.0),
                swapRB=False,
                crop=False,
            )
            _strict_nsfw_net.setInput(blob)
            probabilities = np.asarray(_strict_nsfw_net.forward()).reshape(-1)
            if probabilities.size < 2 or not np.isfinite(probabilities[:2]).all():
                raise ContentScreeningUnavailable("content_screening_unavailable")
            safe_score = float(probabilities[0])
            nsfw_score = float(probabilities[1])
            outputs.append({
                "safe_score": safe_score,
                "nsfw_score": nsfw_score,
                "label": "nsfw" if nsfw_score > safe_score else "safe",
            })
        return outputs
