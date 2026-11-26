"""Ensemble gradient computation for improved adversarial transferability."""

import logging
from typing import Dict, List

import torch
import torch.nn.functional as F

from backend.core.device import get_device, empty_cache, supports_amp
from backend.models.errors import ModelCapabilityUnavailable
from backend.models.ensemble_registry import (
    ENSEMBLE_MODELS,
    IMAGENET_MEAN,
    IMAGENET_STD,
    CLIP_MEAN,
    CLIP_STD,
    load_ensemble_model,
    unload_ensemble_model,
    ensemble_forward_yolo,
    ensemble_forward_clip,
    ensemble_forward_torchvision,
)
from backend.models.yolo_wrapper import (
    compute_yolo_suppression_loss,
    compute_yolo_misclass_loss,
)
from backend.models.clip_wrapper import compute_clip_targeted_loss

logger = logging.getLogger(__name__)


def compute_ensemble_gradient(
    images_01: torch.Tensor,
    model_names: List[str],
    device: torch.device,
    yolo_mode: str = "suppress",
    yolo_target_class: int = 0,
    clip_target_features: torch.Tensor = None,
    clip_original_features: torch.Tensor = None,
    keep_loaded: bool = False,
    yolo_weight: float = 1.0,
    clip_weight: float = 1.0,
) -> torch.Tensor:
    """Compute combined gradient from multiple models for better transferability.

    Each model's gradient is L2-normalized before combining, so no single model
    dominates the combined direction.

    Args:
        images_01: (B, 3, H, W) tensor in [0, 1] range (RGB).
        model_names: List of model names from ENSEMBLE_MODELS registry.
        device: Target torch device.
        yolo_mode: "suppress" or "misclassify" for YOLO models.
        yolo_target_class: Target class for misclassify mode.
        clip_target_features: Pre-encoded CLIP target text features.
        clip_original_features: Pre-encoded CLIP original text features.
        keep_loaded: If True, keep models in memory after use.

    Returns:
        (B, 3, H, W) combined gradient tensor (same size as input).
    """
    B, C, H, W = images_01.shape
    combined_grad = torch.zeros_like(images_01)
    n_successful = 0
    total_weight = 0.0
    use_amp = supports_amp() and device.type != "cpu"

    # Precompute normalization tensors on device
    imagenet_mean = IMAGENET_MEAN.to(device)
    imagenet_std = IMAGENET_STD.to(device)
    clip_mean = CLIP_MEAN.to(device)
    clip_std = CLIP_STD.to(device)

    for name in model_names:
        if name not in ENSEMBLE_MODELS:
            logger.warning(f"Ensemble: unknown model '{name}', skipping")
            continue

        info = ENSEMBLE_MODELS[name]
        model_type = info["type"]
        input_size = info["input_size"]
        if model_type == "yolo":
            model_weight = max(0.0, float(yolo_weight))
        elif model_type == "clip":
            model_weight = max(0.0, float(clip_weight))
        else:
            model_weight = max(
                0.0, (float(yolo_weight) + float(clip_weight)) / 2
            )
        if model_weight == 0:
            logger.debug(
                "Ensemble: skipping %s because its family weight is zero", name
            )
            continue

        try:
            grad = _compute_single_model_gradient(
                images_01=images_01,
                name=name,
                model_type=model_type,
                input_size=input_size,
                device=device,
                use_amp=use_amp,
                yolo_mode=yolo_mode,
                yolo_target_class=yolo_target_class,
                clip_target_features=clip_target_features,
                clip_original_features=clip_original_features,
                imagenet_mean=imagenet_mean,
                imagenet_std=imagenet_std,
                clip_mean=clip_mean,
                clip_std=clip_std,
            )

            # L2-normalize
            grad_norm = grad.norm(p=2) + 1e-8
            combined_grad = combined_grad + model_weight * grad / grad_norm
            n_successful += 1
            total_weight += model_weight

            logger.debug(f"Ensemble: gradient from {name} computed (norm={grad_norm.item():.4f})")

        except ModelCapabilityUnavailable:
            raise
        except Exception as e:
            logger.warning(f"Ensemble: failed to compute gradient for {name}: {e}")

        # Free memory if not keeping loaded
        if not keep_loaded:
            unload_ensemble_model(name)
            empty_cache()

    if n_successful == 0:
        logger.error("Ensemble: no models produced gradients, returning zero gradient")
        return combined_grad

    # Average over successful models
    if total_weight <= 0:
        logger.error("Ensemble: all family weights are zero, returning zero gradient")
        return torch.zeros_like(images_01)
    combined_grad = combined_grad / total_weight
    logger.info(f"Ensemble: combined gradient from {n_successful}/{len(model_names)} models")

    return combined_grad


def _compute_single_model_gradient(
    images_01: torch.Tensor,
    name: str,
    model_type: str,
    input_size: int,
    device: torch.device,
    use_amp: bool,
    yolo_mode: str,
    yolo_target_class: int,
    clip_target_features: torch.Tensor,
    clip_original_features: torch.Tensor,
    imagenet_mean: torch.Tensor,
    imagenet_std: torch.Tensor,
    clip_mean: torch.Tensor,
    clip_std: torch.Tensor,
) -> torch.Tensor:
    """Compute gradient from a single model, resized back to input dimensions."""
    B, C, H, W = images_01.shape

    # Resize to model's expected input size
    resized = F.interpolate(
        images_01, size=(input_size, input_size),
        mode="bilinear", align_corners=False,
    )
    resized = resized.detach()

    if model_type == "yolo":
        grad = _grad_yolo(resized, name, device, use_amp, yolo_mode, yolo_target_class)
    elif model_type == "clip":
        grad = _grad_clip(
            resized, name, device, use_amp,
            clip_target_features, clip_original_features,
            clip_mean, clip_std,
        )
    elif model_type == "torchvision":
        grad = _grad_torchvision(
            resized, name, device, use_amp,
            imagenet_mean, imagenet_std,
        )
    else:
        raise ValueError(f"Unknown model type: {model_type}")

    # Resize gradient back to original size
    if grad.shape[2] != H or grad.shape[3] != W:
        grad = F.interpolate(grad, size=(H, W), mode="bilinear", align_corners=False)

    return grad


def _grad_yolo(
    images: torch.Tensor,
    name: str,
    device: torch.device,
    use_amp: bool,
    yolo_mode: str,
    yolo_target_class: int,
) -> torch.Tensor:
    """Compute gradient for a YOLO model."""
    images = images.detach().requires_grad_(True)

    with torch.autocast(device_type=device.type, enabled=use_amp):
        raw_outputs = ensemble_forward_yolo(name, images)
        if yolo_mode == "suppress":
            loss = compute_yolo_suppression_loss(raw_outputs)
        else:
            loss = compute_yolo_misclass_loss(raw_outputs, yolo_target_class)

    loss.backward()
    return images.grad.data.clone()


def _grad_clip(
    images: torch.Tensor,
    name: str,
    device: torch.device,
    use_amp: bool,
    target_features: torch.Tensor,
    original_features: torch.Tensor,
    clip_mean: torch.Tensor,
    clip_std: torch.Tensor,
) -> torch.Tensor:
    """Compute gradient for a CLIP model."""
    # Normalize for CLIP
    normalized = ((images - clip_mean) / clip_std).detach().requires_grad_(True)

    with torch.autocast(device_type=device.type, enabled=use_amp):
        image_features = ensemble_forward_clip(name, normalized)
        loss = compute_clip_targeted_loss(image_features, target_features, original_features)

    loss.backward()
    # Convert gradient from normalized space to [0,1] space
    return normalized.grad.data.clone() / clip_std


def _grad_torchvision(
    images: torch.Tensor,
    name: str,
    device: torch.device,
    use_amp: bool,
    imagenet_mean: torch.Tensor,
    imagenet_std: torch.Tensor,
) -> torch.Tensor:
    """Compute gradient for a torchvision classifier.

    Uses untargeted attack: maximize the loss for the current predicted class,
    pushing the model toward incorrect predictions.
    """
    # Normalize for ImageNet
    normalized = ((images - imagenet_mean) / imagenet_std).detach().requires_grad_(True)

    with torch.autocast(device_type=device.type, enabled=use_amp):
        logits = ensemble_forward_torchvision(name, normalized)
        # Untargeted: maximize entropy / reduce confidence
        # Use negative of max logit to push away from top prediction
        top_logits, _ = logits.max(dim=-1)
        loss = top_logits.sum()

    loss.backward()
    return normalized.grad.data.clone() / imagenet_std
