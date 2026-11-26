"""Optional visual pixel noise shared by Hide Video 1-4."""

from __future__ import annotations

from typing import Optional

import numpy as np


SUPPORTED_VISUAL_NOISE_TYPES = {"gaussian", "uniform", "salt_pepper"}


def apply_visual_noise(
    frame: np.ndarray,
    enabled: bool = False,
    noise_type: str = "gaussian",
    intensity: float = 0.5,
    rng: Optional[np.random.Generator] = None,
) -> np.ndarray:
    """Apply bounded noise to one BGR uint8 frame.

    ``intensity`` is normalized to 0..1. The maximum amplitudes are deliberately
    conservative so the feature changes pixels without destroying the video.
    """
    if not enabled:
        return frame.copy()
    if noise_type not in SUPPORTED_VISUAL_NOISE_TYPES:
        raise ValueError(f"Unsupported visual noise type: {noise_type}")
    if not 0 <= intensity <= 1:
        raise ValueError("Visual noise intensity must be between 0 and 1")

    generator = rng or np.random.default_rng()
    source = frame.astype(np.float32)

    if noise_type == "gaussian":
        sigma = 1.0 + (intensity * 19.0)
        noisy = source + generator.normal(0.0, sigma, frame.shape)
    elif noise_type == "uniform":
        amplitude = 1.0 + (intensity * 24.0)
        noisy = source + generator.uniform(-amplitude, amplitude, frame.shape)
    else:
        noisy = source.copy()
        probability = 0.0005 + (intensity * 0.0295)
        mask = generator.random(frame.shape[:2])
        noisy[mask < probability / 2] = 0
        noisy[(mask >= probability / 2) & (mask < probability)] = 255

    return np.clip(noisy, 0, 255).astype(np.uint8)


def visual_noise_from_config(frame: np.ndarray, config: dict) -> np.ndarray:
    """Apply visual noise using the public processing request fields."""
    return apply_visual_noise(
        frame,
        enabled=config.get("visual_noise_enabled", False),
        noise_type=config.get("visual_noise_type", "gaussian"),
        intensity=config.get("visual_noise_intensity", 0.5),
    )
