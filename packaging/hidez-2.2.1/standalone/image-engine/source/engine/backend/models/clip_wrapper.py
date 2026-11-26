"""CLIP wrapper with standard inference and gradient-enabled modes."""

import logging
from typing import Dict, List

import cv2
import numpy as np
import torch

from backend.config import CLIP_INPUT_SIZE, DEFAULT_CLIP_PROMPTS
from backend.core.device import get_device
from backend.models.model_cache import get_clip_model

logger = logging.getLogger(__name__)


def clip_classify(
    frames: List[np.ndarray],
    text_prompts: List[str] = None,
) -> List[Dict]:
    """Run CLIP zero-shot classification on a list of BGR frames.

    Uses batch processing for efficiency.

    Args:
        frames: List of (H, W, 3) BGR numpy arrays.
        text_prompts: List of text descriptions to match against.

    Returns:
        List of dicts with 'scores' (prompt -> similarity), 'top_label', 'top_score'.
    """
    if text_prompts is None:
        text_prompts = DEFAULT_CLIP_PROMPTS

    import clip
    model, _ = get_clip_model()
    device = get_device()

    # Encode text prompts (once)
    text_tokens = clip.tokenize(text_prompts).to(device)
    with torch.no_grad():
        text_features = model.encode_text(text_tokens)
        text_features = text_features / text_features.norm(dim=-1, keepdim=True)

    # Batch preprocess all frames
    batch_tensor = clip_batch_preprocess_tensor(frames, device)

    with torch.no_grad():
        image_features = model.encode_image(batch_tensor)
        image_features = image_features / image_features.norm(dim=-1, keepdim=True)

    # Cosine similarity for all frames at once
    similarity = (image_features @ text_features.T).softmax(dim=-1).cpu().numpy()

    outputs = []
    for i in range(len(frames)):
        scores = similarity[i]
        score_dict = {prompt: float(score) for prompt, score in zip(text_prompts, scores)}
        top_idx = scores.argmax()
        outputs.append({
            "scores": score_dict,
            "top_label": text_prompts[int(top_idx)],
            "top_score": float(scores[top_idx]),
        })

    return outputs


def clip_batch_preprocess_tensor(
    frames_bgr: List[np.ndarray],
    device: torch.device = None,
) -> torch.Tensor:
    """Preprocess a batch of frames for CLIP with gradient support.

    Args:
        frames_bgr: List of (H, W, 3) BGR uint8 numpy arrays.
        device: Target device.

    Returns:
        (B, 3, 224, 224) float32 normalized tensor.
    """
    if device is None:
        device = get_device()

    tensors = []
    mean = torch.tensor([0.48145466, 0.4578275, 0.40821073]).view(3, 1, 1)
    std = torch.tensor([0.26862954, 0.26130258, 0.27577711]).view(3, 1, 1)

    for frame_bgr in frames_bgr:
        frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        resized = cv2.resize(frame_rgb, (CLIP_INPUT_SIZE, CLIP_INPUT_SIZE))
        tensor = torch.from_numpy(resized).permute(2, 0, 1).float() / 255.0
        tensor = (tensor - mean) / std
        tensors.append(tensor)

    return torch.stack(tensors).to(device)


def encode_target_text(target_text: str) -> torch.Tensor:
    """Encode a target text description to CLIP text features.

    Args:
        target_text: Target description (e.g., "a dolphin swimming").

    Returns:
        (1, embed_dim) normalized text feature tensor.
    """
    import clip
    model, _ = get_clip_model()
    device = get_device()

    tokens = clip.tokenize([target_text]).to(device)
    with torch.no_grad():
        text_features = model.encode_text(tokens)
        text_features = text_features / text_features.norm(dim=-1, keepdim=True)

    return text_features


def clip_forward_with_grad(img_tensor: torch.Tensor) -> torch.Tensor:
    """Forward pass through CLIP's image encoder preserving gradients.

    Args:
        img_tensor: (B, 3, 224, 224) tensor with requires_grad=True.

    Returns:
        (B, embed_dim) image feature tensor (NOT normalized).
    """
    model, _ = get_clip_model()

    with torch.enable_grad():
        image_features = model.encode_image(img_tensor)

    return image_features


def compute_clip_targeted_loss(
    image_features: torch.Tensor,
    target_text_features: torch.Tensor,
    original_text_features: torch.Tensor = None,
) -> torch.Tensor:
    """Compute loss to push image embedding toward target text.

    Args:
        image_features: (B, embed_dim) from clip_forward_with_grad.
        target_text_features: (1, embed_dim) target text embedding.
        original_text_features: Optional (1, embed_dim) for dual-loss.

    Returns:
        Scalar loss tensor (minimize to maximize target similarity).
    """
    # Normalize image features
    image_features = image_features / image_features.norm(dim=-1, keepdim=True)
    target_text_features = target_text_features / target_text_features.norm(dim=-1, keepdim=True)

    # Maximize cosine similarity to target
    target_sim = (image_features * target_text_features).sum(dim=-1)
    loss = -target_sim.mean()

    # Optional: also minimize similarity to original description
    if original_text_features is not None:
        original_text_features = original_text_features / original_text_features.norm(dim=-1, keepdim=True)
        original_sim = (image_features * original_text_features).sum(dim=-1)
        loss = loss + original_sim.mean()

    return loss
