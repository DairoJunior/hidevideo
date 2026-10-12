"""Singleton model loader — load models once, reuse everywhere."""

import logging
from typing import Optional

import torch

from backend.config import YOLO_MODEL, CLIP_MODEL
from backend.core.device import get_device
from backend.models.local_loading import local_models_only, local_yolo_weight, local_clip_weight

logger = logging.getLogger(__name__)

_yolo_model = None
_yolo_inner_fixed = False
_clip_model = None
_clip_preprocess = None


def get_yolo_model():
    """Get or load the YOLO model (singleton)."""
    global _yolo_model
    if _yolo_model is None:
        from backend.core.model_paths import resolve_yolo_weight
        weight = local_yolo_weight(YOLO_MODEL) if local_models_only() else resolve_yolo_weight(YOLO_MODEL)
        from ultralytics import YOLO
        import numpy as np
        device = get_device()
        logger.info(f"Loading YOLO model: {YOLO_MODEL} on {device}")
        _yolo_model = YOLO(str(weight))
        _yolo_model.to(device)
        dummy = np.zeros((640, 640, 3), dtype=np.uint8)
        _yolo_model.predict(dummy, verbose=False)
        logger.info("YOLO model loaded and warmed up")
    return _yolo_model


def get_clip_model():
    """Get or load the CLIP model and preprocessor (singleton).

    Returns:
        (model, preprocess) tuple.
    """
    global _clip_model, _clip_preprocess
    if _clip_model is None:
        model_source = str(local_clip_weight(CLIP_MODEL)) if local_models_only() else CLIP_MODEL
        import clip
        from backend.core.model_paths import clip_download_root
        device = get_device()
        logger.info(f"Loading CLIP model: {CLIP_MODEL} on {device}")
        _clip_model, _clip_preprocess = clip.load(
            model_source, device=device, download_root=str(clip_download_root())
        )
        logger.info("CLIP model loaded")
    return _clip_model, _clip_preprocess


def get_yolo_inner_model():
    """Get the inner nn.Module from YOLO for gradient-enabled forward pass.

    Returns:
        The raw PyTorch model that preserves the computation graph, on the correct device.
    """
    global _yolo_inner_fixed
    yolo = get_yolo_model()
    inner = yolo.model
    inner.eval()
    if not _yolo_inner_fixed:
        from backend.models.yolo_wrapper import _fix_detect_head_inference_tensors
        _fix_detect_head_inference_tensors(inner)
        _yolo_inner_fixed = True
        logger.info("YOLO detect head inference tensors fixed (one-time)")
    return inner


def unload_models():
    """Free model memory."""
    global _yolo_model, _yolo_inner_fixed, _clip_model, _clip_preprocess
    _yolo_model = None
    _yolo_inner_fixed = False
    _clip_model = None
    _clip_preprocess = None
    from backend.core.device import empty_cache
    empty_cache()
    logger.info("Models unloaded")
