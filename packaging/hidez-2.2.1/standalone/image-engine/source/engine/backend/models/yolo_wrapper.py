"""YOLO wrapper with standard inference and gradient-enabled modes."""

import logging
from typing import Dict, List

import cv2
import numpy as np
import torch
import torch.nn.functional as F

from backend.config import YOLO_CONF_THRESHOLD
from backend.core.device import get_device
from backend.models.model_cache import get_yolo_model, get_yolo_inner_model

logger = logging.getLogger(__name__)


def yolo_classify(frames: List[np.ndarray], conf: float = YOLO_CONF_THRESHOLD) -> List[Dict]:
    """Run standard YOLO inference on a list of BGR frames.

    Args:
        frames: List of (H, W, 3) BGR numpy arrays.
        conf: Confidence threshold.

    Returns:
        List of dicts, each with 'boxes', 'classes', 'confidences', 'names'.
    """
    model = get_yolo_model()
    results_list = model.predict(frames, conf=conf, verbose=False)

    outputs = []
    for results in results_list:
        boxes = results.boxes
        output = {
            "boxes": boxes.xyxy.cpu().numpy().tolist() if len(boxes) > 0 else [],
            "classes": boxes.cls.cpu().numpy().astype(int).tolist() if len(boxes) > 0 else [],
            "confidences": boxes.conf.cpu().numpy().tolist() if len(boxes) > 0 else [],
            "names": [results.names[int(c)] for c in boxes.cls.cpu().numpy()] if len(boxes) > 0 else [],
        }
        outputs.append(output)

    return outputs


def _fix_detect_head_inference_tensors(inner_model):
    """Clone inference tensors in YOLO detect head to allow backward pass.

    Newer ultralytics versions store anchors/strides as inference tensors
    that can't be saved for backward. Cloning makes them regular tensors.
    """
    for module in inner_model.modules():
        cls_name = type(module).__name__
        if cls_name in ("Detect", "v10Detect"):
            for attr in ("anchors", "strides"):
                if hasattr(module, attr):
                    val = getattr(module, attr)
                    if isinstance(val, torch.Tensor):
                        setattr(module, attr, val.clone())


def yolo_forward_with_grad(
    img_tensor: torch.Tensor,
) -> List[torch.Tensor]:
    """Forward pass through YOLO's inner model preserving gradients.

    Args:
        img_tensor: (B, 3, 640, 640) tensor with requires_grad=True.

    Returns:
        Raw detection head outputs (list of tensors).
    """
    inner_model = get_yolo_inner_model()
    device = get_device()
    img_tensor = img_tensor.to(device)

    with torch.enable_grad():
        raw_output = inner_model(img_tensor)

    # raw_output can be a tuple/list of detection heads or a single tensor
    if isinstance(raw_output, torch.Tensor):
        return [raw_output]
    elif isinstance(raw_output, (list, tuple)):
        return [o for o in raw_output if isinstance(o, torch.Tensor)]
    else:
        return [raw_output]


def compute_yolo_suppression_loss(raw_outputs: List[torch.Tensor]) -> torch.Tensor:
    """Compute loss to suppress all detections (make objects undetected).

    The loss sums all objectness/confidence scores across detection heads.
    Maximizing this during adversarial attack = minimizing detections.

    Args:
        raw_outputs: List of raw detection head tensors.

    Returns:
        Scalar loss tensor.
    """
    total_loss = torch.tensor(0.0, requires_grad=True)
    device = get_device()
    total_loss = total_loss.to(device)

    for output in raw_outputs:
        if output.dim() == 3:
            # Shape: (B, num_predictions, 5+num_classes) — already decoded
            # objectness is at index 4
            if output.shape[-1] > 4:
                objectness = output[..., 4].sigmoid()
                total_loss = total_loss + objectness.sum()
        elif output.dim() == 4:
            # Shape: (B, channels, H, W) — raw feature map
            total_loss = total_loss + output.abs().sum()

    return total_loss


def compute_yolo_misclass_loss(
    raw_outputs: List[torch.Tensor],
    target_class: int,
) -> torch.Tensor:
    """Compute loss to misclassify detections to a target class.

    Args:
        raw_outputs: List of raw detection head tensors.
        target_class: Target class index (COCO class ID).

    Returns:
        Scalar loss tensor.
    """
    if target_class is None:
        target_class = 0  # Default to "person" (COCO class 0)

    total_loss = torch.tensor(0.0, requires_grad=True)
    device = get_device()
    total_loss = total_loss.to(device)

    for output in raw_outputs:
        if output.dim() == 3 and output.shape[-1] > 5:
            # Class logits start at index 5
            class_logits = output[..., 5:]
            batch_size, num_preds, num_classes = class_logits.shape

            target = torch.full(
                (batch_size, num_preds),
                target_class,
                dtype=torch.long,
                device=device,
            )

            loss = F.cross_entropy(
                class_logits.reshape(-1, num_classes),
                target.reshape(-1),
            )
            total_loss = total_loss + loss

    return -total_loss  # Negative because we want misclassification
