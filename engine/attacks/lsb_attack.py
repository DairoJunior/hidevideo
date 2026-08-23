"""LSB (Least Significant Bit) steganography attack.

This replicates the technique detected in the Top-02-processed.mp4 video:
- Manipulates the least significant bits of pixel values
- Bias toward even values (LSB → 0), especially in dark regions
- Content-adaptive: stronger effect in darker areas
- Imperceptible to the human eye (changes of ±1 pixel value)

Two sub-modes:
  1. "embed": Embed arbitrary data/noise in LSBs to confuse AI analysis
  2. "cloak": Content-adaptive LSB manipulation that masks the video's
     statistical fingerprint, making AI classification unreliable
"""

import logging
from typing import List

import cv2
import numpy as np

logger = logging.getLogger(__name__)


class LSBAttack:
    """LSB steganography-based video manipulation.

    Replicates the technique found in analyzed processed videos.
    Operates entirely in numpy (no GPU/PyTorch needed).
    """

    def __init__(
        self,
        mode: str = "cloak",
        intensity: float = 1.0,
        target_bias: float = 0.35,
        dark_threshold: int = 64,
        affect_bits: int = 1,
        seed: int = None,
    ):
        """
        Args:
            mode: "cloak" (content-adaptive LSB bias) or "embed" (embed noise pattern).
            intensity: 0.0-1.0, how aggressively to manipulate LSBs.
            target_bias: Target LSB mean for dark regions (detected was ~0.43).
                         Lower = more manipulation. 0.35 is aggressive, 0.45 is subtle.
            dark_threshold: Pixels below this gray value get stronger manipulation.
            affect_bits: Number of least significant bits to affect (1-3).
            seed: Random seed for reproducibility.
        """
        self.mode = mode
        self.intensity = max(0.0, min(1.0, intensity))
        self.target_bias = target_bias
        self.dark_threshold = dark_threshold
        self.affect_bits = min(max(affect_bits, 1), 3)
        self.rng = np.random.RandomState(seed)

    def perturb_frames(
        self,
        frames_bgr: List[np.ndarray],
    ) -> List[np.ndarray]:
        """Apply LSB manipulation to a batch of frames.

        Args:
            frames_bgr: List of (H, W, 3) BGR uint8 arrays.

        Returns:
            List of manipulated (H, W, 3) BGR uint8 arrays.
        """
        if self.mode == "cloak":
            return [self._cloak_frame(f) for f in frames_bgr]
        elif self.mode == "embed":
            return [self._embed_frame(f) for f in frames_bgr]
        else:
            return [self._cloak_frame(f) for f in frames_bgr]

    def _cloak_frame(self, frame: np.ndarray) -> np.ndarray:
        """Content-adaptive LSB cloaking.

        Replicates the detected pattern:
        - Dark regions: strong LSB bias toward 0 (even values)
        - Mid regions: moderate manipulation
        - Bright regions: minimal manipulation
        - Even pixel differences dominate
        """
        result = frame.copy()
        h, w, c = result.shape

        # Convert to gray for brightness mask
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

        # Apply dark threshold: only pixels below threshold get strong effect
        dark_mask = (gray < self.dark_threshold).astype(np.float32)
        mid_mask = ((gray >= self.dark_threshold) & (gray < 192)).astype(np.float32)

        # Combined manipulation strength per pixel
        strength = (
            dark_mask * self.intensity * 0.9 +
            mid_mask * self.intensity * 0.3 +
            (1 - dark_mask - mid_mask) * self.intensity * 0.05
        )

        # Random decision per pixel: manipulate or not
        random_mask = self.rng.random((h, w)) < strength

        for ch in range(c):
            channel = result[:, :, ch].astype(np.int16)

            if self.affect_bits == 1:
                # Force LSB to 0 (make values even) where mask is True
                # This is exactly the pattern detected in Top-02
                lsb = channel & 1
                # Where random_mask is True AND current LSB is 1, subtract 1
                correction = lsb * random_mask.astype(np.int16)
                channel = channel - correction
            elif self.affect_bits == 2:
                # Affect 2 LSBs: round to nearest multiple of 4
                mask_2d = random_mask.astype(np.int16)
                channel = (channel >> 2) << 2  # Clear 2 LSBs
                # Add small random offset for naturalness
                noise = self.rng.randint(0, 2, (h, w)).astype(np.int16)
                channel = channel + noise * mask_2d
            else:
                # Affect 3 LSBs: round to nearest multiple of 8
                mask_2d = random_mask.astype(np.int16)
                channel = (channel >> 3) << 3
                noise = self.rng.randint(0, 4, (h, w)).astype(np.int16)
                channel = channel + noise * mask_2d

            result[:, :, ch] = np.clip(channel, 0, 255).astype(np.uint8)

        return result

    def _embed_frame(self, frame: np.ndarray) -> np.ndarray:
        """Embed pseudo-random noise pattern in LSBs.

        This creates a structured noise floor in the least significant bits
        that can confuse AI models relying on fine-grained pixel statistics.
        """
        result = frame.copy()
        h, w, c = result.shape

        # Generate deterministic pseudo-random pattern
        pattern = self.rng.randint(0, 2, (h, w, c)).astype(np.uint8)

        # Intensity mask based on content
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        strength = np.clip(1.0 - gray.astype(np.float32) / 255.0, 0, 1)
        strength = (strength * self.intensity * 255).astype(np.uint8)
        strength_3ch = np.stack([strength] * 3, axis=-1)

        # Apply: replace LSBs with pattern where strength is high enough
        embed_mask = (self.rng.random((h, w, c)) * 255 < strength_3ch).astype(np.uint8)

        # Clear LSB and set new value
        cleared = result & 0xFE  # Clear LSB
        new_lsb = pattern * embed_mask
        result = cleared | new_lsb

        return result
