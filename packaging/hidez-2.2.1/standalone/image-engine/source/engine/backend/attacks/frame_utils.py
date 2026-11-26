"""Shared frame conversion utilities for attack modules."""

from typing import List

import cv2
import numpy as np
import torch


def frames_to_tensor(frames_bgr: List[np.ndarray], device: torch.device) -> torch.Tensor:
    """Convert BGR uint8 frames to a batched [0,1] RGB tensor.

    Args:
        frames_bgr: List of (H, W, 3) BGR uint8 arrays.
        device: Target torch device.

    Returns:
        (B, 3, H, W) float32 tensor in [0, 1] on device.
    """
    tensors = []
    for frame in frames_bgr:
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        t = torch.from_numpy(rgb).permute(2, 0, 1).float() / 255.0
        tensors.append(t)
    return torch.stack(tensors).to(device)


def tensor_to_frames(tensor: torch.Tensor) -> List[np.ndarray]:
    """Convert a batched [0,1] RGB tensor back to BGR uint8 frames.

    Args:
        tensor: (B, 3, H, W) float32 tensor in [0, 1].

    Returns:
        List of (H, W, 3) BGR uint8 arrays.
    """
    frames = []
    for i in range(tensor.shape[0]):
        rgb = (tensor[i].cpu().permute(1, 2, 0).numpy() * 255).astype(np.uint8)
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        frames.append(bgr)
    return frames


def frames_to_resized_tensors(
    frames_bgr: List[np.ndarray],
    size: tuple,
    device: torch.device,
) -> List[torch.Tensor]:
    """Convert BGR frames to individual pre-resized [0,1] RGB tensors.

    Args:
        frames_bgr: List of (H, W, 3) BGR uint8 arrays.
        size: (height, width) target resolution.
        device: Target torch device.

    Returns:
        List of (1, 3, H, W) float32 tensors in [0, 1] on device.
    """
    result = []
    for frame in frames_bgr:
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        resized = cv2.resize(rgb, (size[1], size[0]))
        t = torch.from_numpy(resized).permute(2, 0, 1).float() / 255.0
        result.append(t.unsqueeze(0).to(device))
    return result
