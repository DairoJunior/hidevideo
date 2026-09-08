"""Perturbation engine: apply adversarial attacks to frame batches."""

import logging
from typing import Callable, Dict, List, Optional

import cv2
import numpy as np

from engine.attacks.yolo_attack import YOLOAttack
from engine.attacks.clip_attack import CLIPAttack
from engine.attacks.combined_attack import CombinedAttack
from engine.attacks.lsb_attack import LSBAttack
from engine.attacks.uap_attack import UAPAttack
from engine.core.device import empty_cache

logger = logging.getLogger(__name__)


def create_attack(config: Dict):
    """Factory to create the appropriate attack based on config.

    Config keys:
        hide_mode: "hide_video_1" (adversarial perturbation) or "hide_video_2" (LSB stego)
        target_model: "yolo", "clip", or "both"
        method: "fgsm" or "pgd"
        eps: float (default 4/255)
        alpha: float (default 1/255)
        steps: int (PGD steps)
        yolo_mode: "suppress" or "misclassify"
        yolo_target_class: int (for misclassify mode)
        clip_target_text: str (target description for CLIP)
        clip_original_text: str (optional, current description)
        lambda_yolo: float (weight for YOLO in combined attack)
        lambda_clip: float (weight for CLIP in combined attack)
        lsb_mode: "cloak" or "embed"
        lsb_intensity: float 0-1
        lsb_affect_bits: int 1-3
    """
    hide_mode = config.get("hide_mode", "hide_video_1")

    # Hide Video 2: LSB steganography attack
    if hide_mode == "hide_video_2":
        return LSBAttack(
            mode=config.get("lsb_mode", "cloak"),
            intensity=config.get("lsb_intensity", 0.8),
            target_bias=config.get("lsb_target_bias", 0.35),
            dark_threshold=config.get("lsb_dark_threshold", 64),
            affect_bits=config.get("lsb_affect_bits", 1),
        )

    # UAP mode: universal adversarial perturbation
    if config.get("uap_mode"):
        return create_uap_attack(config)

    # Hide Video 1: adversarial perturbation attack
    target = config.get("target_model", "both")
    method = config.get("method", "pgd")
    eps = config.get("eps", 4 / 255)
    alpha = config.get("alpha", 1 / 255)
    steps = config.get("steps", 10)

    if target == "yolo":
        return YOLOAttack(
            eps=eps,
            alpha=alpha,
            steps=steps,
            method=method,
            attack_mode=config.get("yolo_mode", "suppress"),
            target_class=config.get("yolo_target_class"),
        )
    elif target == "clip":
        return CLIPAttack(
            target_text=config.get("clip_target_text", "an empty room"),
            original_text=config.get("clip_original_text"),
            eps=eps,
            alpha=alpha,
            steps=steps,
            method=method,
        )
    else:  # "both"
        return CombinedAttack(
            target_text=config.get("clip_target_text", "an empty room"),
            original_text=config.get("clip_original_text"),
            yolo_mode=config.get("yolo_mode", "suppress"),
            yolo_target_class=config.get("yolo_target_class"),
            eps=eps,
            alpha=alpha,
            steps=steps,
            lambda_yolo=config.get("lambda_yolo", 0.5),
            lambda_clip=config.get("lambda_clip", 0.5),
            ensemble_models=config.get("ensemble_models"),
            compression_robust=config.get("compression_robust", False),
            hash_attack=config.get("hash_attack", False),
            lambda_hash=config.get("lambda_hash", 0.3),
            embedding_diversity=config.get("embedding_diversity", False),
            lambda_diversity=config.get("lambda_diversity", 0.3),
            nsfw_attack=config.get("nsfw_attack", False),
            lambda_nsfw=config.get("lambda_nsfw", 0.4),
            nsfw_feature_weight=config.get("nsfw_feature_weight", 0.5),
            ocr_attack=config.get("ocr_attack", False),
            lambda_ocr=config.get("lambda_ocr", 0.3),
            ocr_feature_weight=config.get("ocr_feature_weight", 0.5),
            face_attack=config.get("face_attack", False),
            lambda_face=config.get("lambda_face", 0.3),
            face_feature_weight=config.get("face_feature_weight", 0.5),
            face_mode=config.get("face_mode", "disrupt"),
            face_reference_id=config.get("face_reference_id"),
            face_reference_paths=config.get("face_reference_paths"),
            face_ensemble=config.get("face_ensemble", False),
            face_freq_attack=config.get("face_freq_attack", False),
            face_makeup_attack=config.get("face_makeup_attack", False),
        )


def perturb_frames_batch(
    frames: List[np.ndarray],
    attack,
    batch_size: int = 8,
    keyframe_interval: int = 1,
    progress_callback: Optional[Callable] = None,
    progress_base: float = 30.0,
    progress_range: float = 50.0,
) -> List[np.ndarray]:
    """Apply adversarial perturbation to frames with batching and keyframe propagation.

    Args:
        frames: List of BGR numpy frames (all frames, including non-keyframes).
        attack: Attack instance (YOLOAttack, CLIPAttack, or CombinedAttack).
        batch_size: Number of frames per attack batch.
        keyframe_interval: Perturb every Nth frame, interpolate the rest.
        progress_callback: fn(percent, message).
        progress_base: Starting progress percent.
        progress_range: Progress range for this stage.

    Returns:
        List of perturbed BGR numpy frames (same length as input).
    """
    total = len(frames)
    perturbed = [None] * total

    # Identify keyframes
    keyframe_indices = list(range(0, total, max(keyframe_interval, 1)))
    total_keyframes = len(keyframe_indices)

    logger.info(
        f"Perturbing {total_keyframes} keyframes out of {total} frames "
        f"(interval={keyframe_interval})"
    )

    # Process keyframes in batches
    processed = 0
    for batch_start in range(0, total_keyframes, batch_size):
        batch_kf_indices = keyframe_indices[batch_start:batch_start + batch_size]
        batch_frames = [frames[i] for i in batch_kf_indices]

        # Run attack on batch
        perturbed_batch = attack.perturb_frames(batch_frames)

        for ki, pi in zip(batch_kf_indices, perturbed_batch):
            perturbed[ki] = pi

        processed += len(batch_kf_indices)

        if progress_callback:
            progress = progress_base + progress_range * (processed / total_keyframes)
            progress_callback(
                progress,
                f"Perturbing keyframe {processed}/{total_keyframes}",
            )

        if (batch_start // batch_size) % 3 == 0:
            empty_cache()

    empty_cache()

    # Interpolate non-keyframe perturbations
    if keyframe_interval > 1:
        _interpolate_perturbations(frames, perturbed, keyframe_indices)

    # Fill any remaining None frames with originals
    for i in range(total):
        if perturbed[i] is None:
            perturbed[i] = frames[i]

    # Apply temporal noise smoothing to reduce inter-frame variance
    if total > 2:
        _temporal_smooth_perturbations(frames, perturbed)

    return perturbed


def _interpolate_perturbations(
    originals: List[np.ndarray],
    perturbed: List[np.ndarray],
    keyframe_indices: List[int],
):
    """Linearly interpolate perturbations between keyframes.

    Modifies `perturbed` list in place.
    """
    for ki in range(len(keyframe_indices) - 1):
        start_idx = keyframe_indices[ki]
        end_idx = keyframe_indices[ki + 1]

        if perturbed[start_idx] is None or perturbed[end_idx] is None:
            continue

        # Compute deltas at keyframes
        delta_start = perturbed[start_idx].astype(np.float32) - originals[start_idx].astype(np.float32)
        delta_end = perturbed[end_idx].astype(np.float32) - originals[end_idx].astype(np.float32)

        span = end_idx - start_idx
        for j in range(1, span):
            t = j / span  # Interpolation factor
            delta = delta_start * (1 - t) + delta_end * t
            interpolated = originals[start_idx + j].astype(np.float32) + delta
            perturbed[start_idx + j] = np.clip(interpolated, 0, 255).astype(np.uint8)

    # Handle frames after last keyframe (use last keyframe's perturbation)
    if keyframe_indices:
        last_kf = keyframe_indices[-1]
        if perturbed[last_kf] is not None:
            delta_last = perturbed[last_kf].astype(np.float32) - originals[last_kf].astype(np.float32)
            for i in range(last_kf + 1, len(originals)):
                if perturbed[i] is None:
                    interpolated = originals[i].astype(np.float32) + delta_last
                    perturbed[i] = np.clip(interpolated, 0, 255).astype(np.uint8)


def _temporal_smooth_perturbations(
    originals: List[np.ndarray],
    perturbed: List[np.ndarray],
    kernel_size: int = 3,
):
    """Apply Gaussian temporal smoothing to perturbation deltas.

    This reduces inter-frame noise variance, making the perturbation pattern
    more temporally consistent and harder to detect via temporal analysis.
    Uses a sliding window of 3 frames to avoid storing all deltas in memory.

    Modifies `perturbed` list in place.
    """
    total = len(perturbed)
    if total < kernel_size:
        return

    # Sliding window: keep only 3 deltas in memory at a time
    # Gaussian weights: [0.25, 0.5, 0.25]
    delta_prev = perturbed[0].astype(np.float32) - originals[0].astype(np.float32)
    delta_curr = perturbed[1].astype(np.float32) - originals[1].astype(np.float32)

    for i in range(1, total - 1):
        delta_next = perturbed[i + 1].astype(np.float32) - originals[i + 1].astype(np.float32)

        smoothed_delta = 0.25 * delta_prev + 0.5 * delta_curr + 0.25 * delta_next
        smoothed = originals[i].astype(np.float32) + smoothed_delta
        perturbed[i] = np.clip(smoothed, 0, 255).astype(np.uint8)

        # Slide window forward
        delta_prev = delta_curr
        delta_curr = delta_next

    logger.debug(f"Applied temporal smoothing to {total - 2} frames")


def create_uap_attack(config: Dict) -> UAPAttack:
    """Create a UAP attack instance from config."""
    from engine.config import DEFAULT_UAP_EPOCHS, DEFAULT_UAP_SAMPLE_SIZE

    return UAPAttack(
        target_model=config.get("target_model", "both"),
        target_text=config.get("clip_target_text", "an empty room"),
        original_text=config.get("clip_original_text"),
        yolo_mode=config.get("yolo_mode", "suppress"),
        yolo_target_class=config.get("yolo_target_class"),
        eps=config.get("eps", 4 / 255),
        alpha=config.get("alpha", 1 / 255),
        epochs=config.get("uap_epochs", DEFAULT_UAP_EPOCHS),
        lambda_yolo=config.get("lambda_yolo", 0.5),
        lambda_clip=config.get("lambda_clip", 0.5),
        ensemble_models=config.get("ensemble_models"),
        compression_robust=config.get("compression_robust", False),
        hash_attack=config.get("hash_attack", False),
        lambda_hash=config.get("lambda_hash", 0.3),
        embedding_diversity=config.get("embedding_diversity", False),
        lambda_diversity=config.get("lambda_diversity", 0.3),
        nsfw_attack=config.get("nsfw_attack", False),
        lambda_nsfw=config.get("lambda_nsfw", 0.4),
        nsfw_feature_weight=config.get("nsfw_feature_weight", 0.5),
        ocr_attack=config.get("ocr_attack", False),
        lambda_ocr=config.get("lambda_ocr", 0.3),
        ocr_feature_weight=config.get("ocr_feature_weight", 0.5),
        face_attack=config.get("face_attack", False),
        lambda_face=config.get("lambda_face", 0.3),
        face_feature_weight=config.get("face_feature_weight", 0.5),
        face_mode=config.get("face_mode", "disrupt"),
        face_reference_id=config.get("face_reference_id"),
        face_reference_paths=config.get("face_reference_paths"),
        face_ensemble=config.get("face_ensemble", False),
        face_freq_attack=config.get("face_freq_attack", False),
        face_makeup_attack=config.get("face_makeup_attack", False),
    )
