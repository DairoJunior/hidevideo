"""Ensemble model registry — load and manage multiple models for ensemble attacks."""

import logging
import re
from typing import Dict, List, Tuple

import torch
import torch.nn.functional as F

from backend.core.device import get_device, empty_cache
from backend.models.errors import ModelCapabilityUnavailable
from backend.models.local_loading import (
    local_models_only, local_yolo_weight, local_clip_weight, local_torchvision_weight,
)

logger = logging.getLogger(__name__)

# Cached ensemble models: name -> (model, input_size, model_type)
_ensemble_cache: Dict[str, Tuple] = {}

# Registry of available ensemble models
ENSEMBLE_MODELS = {
    # YOLO variants
    "yolov8n": {
        "type": "yolo",
        "input_size": 640,
        "description": "YOLOv8 Nano (default)",
        "weight": "yolov8n.pt",
    },
    "yolov8s": {
        "type": "yolo",
        "input_size": 640,
        "description": "YOLOv8 Small",
        "weight": "yolov8s.pt",
    },
    "yolov8m": {
        "type": "yolo",
        "input_size": 640,
        "description": "YOLOv8 Medium",
        "weight": "yolov8m.pt",
    },
    # CLIP variants
    "ViT-B/32": {
        "type": "clip",
        "input_size": 224,
        "description": "CLIP ViT-B/32 (default)",
    },
    "RN50": {
        "type": "clip",
        "input_size": 224,
        "description": "CLIP ResNet-50",
    },
    # torchvision classifiers
    "resnet50": {
        "type": "torchvision",
        "input_size": 224,
        "description": "ResNet-50 (ImageNet)",
    },
    "efficientnet_b0": {
        "type": "torchvision",
        "input_size": 224,
        "description": "EfficientNet-B0 (ImageNet)",
    },
    "vit_b_16": {
        "type": "torchvision",
        "input_size": 224,
        "description": "ViT-B/16 (ImageNet)",
    },
    "densenet121": {
        "type": "torchvision",
        "input_size": 224,
        "description": "DenseNet-121 (ImageNet)",
    },
}

# ImageNet normalization
IMAGENET_MEAN = torch.tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1)
IMAGENET_STD = torch.tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1)

CLIP_MEAN = torch.tensor([0.48145466, 0.4578275, 0.40821073]).view(1, 3, 1, 1)
CLIP_STD = torch.tensor([0.26862954, 0.26130258, 0.27577711]).view(1, 3, 1, 1)


def get_available_models() -> Dict[str, dict]:
    """Return the registry of available ensemble models."""
    return ENSEMBLE_MODELS.copy()


def _load_yolo_model(name: str):
    """Load a YOLO variant for ensemble."""
    from backend.core.model_paths import resolve_yolo_weight
    weight = ENSEMBLE_MODELS[name]["weight"]
    path = local_yolo_weight(weight) if local_models_only() else resolve_yolo_weight(weight)
    from ultralytics import YOLO
    import numpy as np

    device = get_device()
    logger.info(f"Ensemble: loading YOLO model {name} ({weight})")

    model = YOLO(str(path))
    model.to(device)
    # Warmup
    dummy = np.zeros((640, 640, 3), dtype=np.uint8)
    model.predict(dummy, verbose=False)

    # Get inner model for gradient access
    inner = model.model
    inner.eval()

    # Fix detect head tensors (same as model_cache)
    from backend.models.yolo_wrapper import _fix_detect_head_inference_tensors
    _fix_detect_head_inference_tensors(inner)

    return inner


def _load_clip_model(name: str):
    """Load a CLIP variant for ensemble."""
    from backend.config import CLIP_MODEL
    if name == CLIP_MODEL:
        from backend.models.model_cache import get_clip_model
        model, _ = get_clip_model()
        return model

    model_source = str(local_clip_weight(name)) if local_models_only() else name
    import clip
    from backend.core.model_paths import clip_download_root

    device = get_device()
    logger.info(f"Ensemble: loading CLIP model {name}")
    model, _ = clip.load(model_source, device=device, download_root=str(clip_download_root()))
    return model


def _load_torchvision_model(name: str):
    """Load a torchvision classifier for ensemble."""
    import torchvision.models as models

    device = get_device()
    logger.info(f"Ensemble: loading torchvision model {name}")

    model_loaders = {
        "resnet50": ("resnet50", "ResNet50_Weights"),
        "efficientnet_b0": ("efficientnet_b0", "EfficientNet_B0_Weights"),
        "vit_b_16": ("vit_b_16", "ViT_B_16_Weights"),
        "densenet121": ("densenet121", "DenseNet121_Weights"),
    }

    if name not in model_loaders:
        raise ValueError(f"Unknown torchvision model: {name}")

    constructor_name, weights_name = model_loaders[name]
    weights = getattr(models, weights_name).DEFAULT
    if local_models_only():
        path = local_torchvision_weight(weights)
        try:
            model = getattr(models, constructor_name)(weights=None)
            state = torch.load(path, map_location=device, weights_only=True)
            if name == "densenet121":
                # Match torchvision's migration for original DenseNet checkpoints.
                pattern = re.compile(
                    r"^(.*denselayer\d+\.(?:norm|relu|conv))\.((?:[12])\.(?:weight|bias|running_mean|running_var))$"
                )
                for key in list(state):
                    match = pattern.match(key)
                    if match:
                        state[match.group(1) + match.group(2)] = state.pop(key)
            model.load_state_dict(state, strict=True)
        except Exception:
            raise ModelCapabilityUnavailable(("vision_ensemble_processor",)) from None
    else:
        model = getattr(models, constructor_name)(weights=weights)
    model.eval()
    model.to(device)
    return model


def load_ensemble_model(name: str):
    """Load an ensemble model by name (cached)."""
    if name in _ensemble_cache:
        return _ensemble_cache[name]

    if name not in ENSEMBLE_MODELS:
        raise ValueError(f"Unknown ensemble model: {name}. Available: {list(ENSEMBLE_MODELS.keys())}")

    info = ENSEMBLE_MODELS[name]
    model_type = info["type"]

    if model_type == "yolo":
        model = _load_yolo_model(name)
    elif model_type == "clip":
        model = _load_clip_model(name)
    elif model_type == "torchvision":
        model = _load_torchvision_model(name)
    else:
        raise ValueError(f"Unknown model type: {model_type}")

    _ensemble_cache[name] = model
    return model


def unload_ensemble_model(name: str):
    """Unload a specific ensemble model to free memory."""
    if name in _ensemble_cache:
        del _ensemble_cache[name]
        empty_cache()
        logger.info(f"Ensemble: unloaded {name}")


def unload_all_ensemble_models():
    """Unload all cached ensemble models."""
    _ensemble_cache.clear()
    empty_cache()
    logger.info("Ensemble: all models unloaded")


def ensemble_forward_yolo(name: str, img_tensor: torch.Tensor) -> List[torch.Tensor]:
    """Forward pass through a YOLO ensemble model with gradients."""
    model = load_ensemble_model(name)
    device = get_device()
    img_tensor = img_tensor.to(device)

    with torch.enable_grad():
        raw_output = model(img_tensor)

    if isinstance(raw_output, torch.Tensor):
        return [raw_output]
    elif isinstance(raw_output, (list, tuple)):
        return [o for o in raw_output if isinstance(o, torch.Tensor)]
    return [raw_output]


def ensemble_forward_clip(name: str, img_tensor: torch.Tensor) -> torch.Tensor:
    """Forward pass through a CLIP ensemble model with gradients."""
    model = load_ensemble_model(name)

    with torch.enable_grad():
        image_features = model.encode_image(img_tensor)

    return image_features


def ensemble_forward_torchvision(name: str, img_tensor: torch.Tensor) -> torch.Tensor:
    """Forward pass through a torchvision ensemble model with gradients."""
    model = load_ensemble_model(name)

    with torch.enable_grad():
        logits = model(img_tensor)

    return logits
