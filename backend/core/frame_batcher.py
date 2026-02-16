"""Frame batching: convert numpy frames to PyTorch tensors in batches."""

import logging
from pathlib import Path
from typing import List, Tuple

import cv2
import numpy as np
import torch

from backend.core.device import get_device, empty_cache

logger = logging.getLogger(__name__)


def numpy_to_tensor(
    frame_bgr: np.ndarray,
    device: torch.device = None,
    requires_grad: bool = False,
) -> torch.Tensor:
    """Convert a single BGR numpy frame to a normalized RGB tensor.

    Args:
        frame_bgr: (H, W, 3) BGR uint8 numpy array.
        device: Target device.
        requires_grad: Whether to enable gradient computation.

    Returns:
        (3, H, W) float32 tensor in [0, 1] range.
    """
    if device is None:
        device = get_device()

    # BGR -> RGB
    frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)

    # HWC -> CHW, uint8 -> float32 [0, 1]
    tensor = torch.from_numpy(frame_rgb).permute(2, 0, 1).float() / 255.0

    tensor = tensor.to(device)
    if requires_grad:
        tensor.requires_grad_(True)

    return tensor


def tensor_to_numpy(tensor: torch.Tensor) -> np.ndarray:
    """Convert a tensor back to a BGR numpy frame.

    Args:
        tensor: (3, H, W) float32 tensor in [0, 1] range.

    Returns:
        (H, W, 3) BGR uint8 numpy array.
    """
    # Clamp to valid range
    tensor = tensor.detach().cpu().clamp(0, 1)

    # CHW -> HWC, float32 -> uint8
    frame_rgb = (tensor.permute(1, 2, 0).numpy() * 255).astype(np.uint8)

    # RGB -> BGR
    frame_bgr = cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2BGR)
    return frame_bgr


def batch_frames(
    frame_list: List[np.ndarray],
    device: torch.device = None,
    requires_grad: bool = False,
) -> torch.Tensor:
    """Convert a list of BGR numpy frames to a batched tensor.

    Args:
        frame_list: List of (H, W, 3) BGR uint8 numpy arrays.
        device: Target device.
        requires_grad: Whether to enable gradient computation.

    Returns:
        (B, 3, H, W) float32 tensor in [0, 1] range.
    """
    if device is None:
        device = get_device()

    tensors = []
    for frame in frame_list:
        frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        t = torch.from_numpy(frame_rgb).permute(2, 0, 1).float() / 255.0
        tensors.append(t)

    batch = torch.stack(tensors).to(device)
    if requires_grad:
        batch.requires_grad_(True)

    return batch


def unbatch_frames(batch_tensor: torch.Tensor) -> List[np.ndarray]:
    """Convert a batched tensor back to list of BGR numpy frames.

    Args:
        batch_tensor: (B, 3, H, W) float32 tensor.

    Returns:
        List of (H, W, 3) BGR uint8 numpy arrays.
    """
    frames = []
    for i in range(batch_tensor.shape[0]):
        frames.append(tensor_to_numpy(batch_tensor[i]))
    return frames


def load_frames_from_disk(
    frames_dir: str,
    start_idx: int = 0,
    count: int = None,
) -> Tuple[List[int], List[np.ndarray]]:
    """Load frames from disk.

    Args:
        frames_dir: Directory with frame_XXXXXX.png files.
        start_idx: Skip this many files from the start.
        count: Max number of frames to load. None = all.

    Returns:
        (frame_indices, frames) tuple.
    """
    frames_path = Path(frames_dir)
    frame_files = sorted(frames_path.glob("frame_*.png"))

    if start_idx > 0:
        frame_files = frame_files[start_idx:]
    if count is not None:
        frame_files = frame_files[:count]

    indices = []
    frames = []
    for f in frame_files:
        idx = int(f.stem.split("_")[1])
        frame = cv2.imread(str(f))
        if frame is not None:
            indices.append(idx)
            frames.append(frame)

    return indices, frames


def find_optimal_batch_size(
    model_forward_fn,
    input_shape: Tuple[int, ...],
    device: torch.device = None,
    max_batch: int = 32,
) -> int:
    """Auto-tune batch size by trying progressively smaller sizes.

    Args:
        model_forward_fn: A callable that takes a tensor and returns output.
        input_shape: Shape of a single input (C, H, W).
        device: Target device.
        max_batch: Maximum batch size to try.

    Returns:
        Optimal batch size.
    """
    if device is None:
        device = get_device()

    for batch_size in [max_batch, 16, 8, 4, 2, 1]:
        if batch_size > max_batch:
            continue
        try:
            dummy = torch.randn(batch_size, *input_shape, device=device, requires_grad=True)
            output = model_forward_fn(dummy)
            if isinstance(output, (list, tuple)):
                loss = sum(o.sum() for o in output if isinstance(o, torch.Tensor))
            else:
                loss = output.sum()
            loss.backward()
            del dummy, output, loss
            empty_cache()
            logger.info(f"Optimal batch size: {batch_size}")
            return batch_size
        except RuntimeError:
            empty_cache()
            continue

    return 1
