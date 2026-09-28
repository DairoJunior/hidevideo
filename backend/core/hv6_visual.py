"""Optional visual layer owned exclusively by Hide Video 6."""

from __future__ import annotations

from typing import Optional

import numpy as np


HV6_VISUAL_TYPES = {"gaussian", "uniform", "salt_pepper"}


def apply_hv6_visual_layer(
    frame: np.ndarray,
    *,
    enabled: bool,
    noise_type: str,
    intensity: float,
    rng: Optional[np.random.Generator] = None,
) -> np.ndarray:
    if not enabled:
        return frame.copy()
    if noise_type not in HV6_VISUAL_TYPES or not 0 <= intensity <= 1:
        raise ValueError("Invalid HV6 visual layer")
    generator = rng or np.random.default_rng()
    source = frame.astype(np.float32)
    if noise_type == "gaussian":
        result = source + generator.normal(0, 0.5 + intensity * 7.5, frame.shape)
    elif noise_type == "uniform":
        amplitude = 0.5 + intensity * 9.5
        result = source + generator.uniform(-amplitude, amplitude, frame.shape)
    else:
        result = source.copy()
        probability = 0.0002 + intensity * 0.0098
        mask = generator.random(frame.shape[:2])
        result[mask < probability / 2] = 0
        result[(mask >= probability / 2) & (mask < probability)] = 255
    return np.clip(result, 0, 255).astype(np.uint8)


def hv6_visual_from_config(frame: np.ndarray, config: dict) -> np.ndarray:
    return apply_hv6_visual_layer(
        frame,
        enabled=bool(config.get("hv6_visual_enabled", False)),
        noise_type=str(config.get("hv6_visual_type", "gaussian")),
        intensity=float(config.get("hv6_visual_intensity", 0.25)),
    )
