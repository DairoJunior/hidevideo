"""Anti-perceptual-hash attack using differentiable pHash/dHash.

Maximizes Hamming distance between perceptual hashes of original and
perturbed frames for controlled, local perceptual-signature comparisons and
similarity-based detection.

Uses soft (differentiable) hash implementations with sigmoid approximations
to allow gradient flow through the hashing operations.
"""

import logging
from typing import Dict, List

import cv2
import numpy as np
import torch
import torch.nn.functional as F

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════
# Differentiable hash functions (for PGD)
# ═══════════════════════════════════════════

def _dct_2d_matrix(n: int, device: torch.device, dtype: torch.dtype) -> torch.Tensor:
    """Build DCT-II basis matrix of size n."""
    import math
    basis = torch.zeros(n, n, device=device, dtype=dtype)
    for k in range(n):
        for i in range(n):
            if k == 0:
                basis[k, i] = 1.0 / math.sqrt(n)
            else:
                basis[k, i] = math.sqrt(2.0 / n) * math.cos(
                    math.pi * (2 * i + 1) * k / (2 * n)
                )
    return basis


def compute_phash_soft(
    image_01: torch.Tensor,
    temperature: float = 10.0,
) -> torch.Tensor:
    """Differentiable perceptual hash (pHash).

    Steps:
    1. Resize to 32x32
    2. Convert to grayscale
    3. Apply 2D DCT
    4. Take top-left 8x8 (excluding DC component) → 63 values
    5. Soft threshold by median using sigmoid

    Args:
        image_01: (B, 3, H, W) tensor in [0, 1] RGB.
        temperature: Sigmoid temperature (higher = sharper threshold).

    Returns:
        (B, 63) soft hash vector with values in [0, 1].
    """
    B = image_01.shape[0]
    device = image_01.device
    dtype = image_01.dtype

    # Resize to 32x32
    small = F.interpolate(image_01, size=(32, 32), mode="bilinear", align_corners=False)

    # Convert to grayscale
    gray = 0.299 * small[:, 0] + 0.587 * small[:, 1] + 0.114 * small[:, 2]  # (B, 32, 32)

    # Apply 2D DCT via matrix multiplication
    basis = _dct_2d_matrix(32, device, dtype)
    dct = basis @ gray @ basis.T  # (B, 32, 32)

    # Take top-left 8x8, excluding DC component (0,0)
    low_freq = dct[:, :8, :8]  # (B, 8, 8)
    # Flatten and remove DC
    flat = low_freq.reshape(B, 64)
    flat = flat[:, 1:]  # (B, 63) — exclude DC

    # Soft threshold by median
    median = flat.median(dim=-1, keepdim=True).values
    soft_hash = torch.sigmoid((flat - median) * temperature)

    return soft_hash


def compute_dhash_soft(
    image_01: torch.Tensor,
    temperature: float = 10.0,
) -> torch.Tensor:
    """Differentiable difference hash (dHash).

    Steps:
    1. Resize to 9x8
    2. Convert to grayscale
    3. Compare adjacent horizontal pixels using sigmoid

    Args:
        image_01: (B, 3, H, W) tensor in [0, 1] RGB.
        temperature: Sigmoid temperature.

    Returns:
        (B, 64) soft hash vector with values in [0, 1].
    """
    # Resize to 9x8
    small = F.interpolate(image_01, size=(8, 9), mode="bilinear", align_corners=False)

    # Convert to grayscale
    gray = 0.299 * small[:, 0] + 0.587 * small[:, 1] + 0.114 * small[:, 2]  # (B, 8, 9)

    # Compare adjacent pixels: is left > right?
    diff = gray[:, :, 1:] - gray[:, :, :8]  # (B, 8, 8)
    soft_hash = torch.sigmoid(diff * temperature)

    return soft_hash.reshape(small.shape[0], 64)


def compute_hash_divergence_loss(
    perturbed: torch.Tensor,
    original: torch.Tensor,
    hash_types: List[str] = None,
    temperature: float = 10.0,
) -> torch.Tensor:
    """Compute loss that maximizes Hamming distance between hashes.

    Minimizing this loss maximizes the hash divergence.

    Args:
        perturbed: (B, 3, H, W) perturbed images in [0, 1].
        original: (B, 3, H, W) original images in [0, 1].
        hash_types: List of hash types to use. Default: ["phash", "dhash"].
        temperature: Sigmoid temperature for soft hashing.

    Returns:
        Scalar loss (minimize to maximize hash divergence).
    """
    if hash_types is None:
        hash_types = ["phash", "dhash"]

    total_loss = torch.tensor(0.0, device=perturbed.device)
    n_hashes = 0

    for hash_type in hash_types:
        if hash_type == "phash":
            hash_fn = compute_phash_soft
        elif hash_type == "dhash":
            hash_fn = compute_dhash_soft
        else:
            continue

        with torch.no_grad():
            orig_hash = hash_fn(original, temperature)
        pert_hash = hash_fn(perturbed, temperature)

        # Hamming distance = sum of |differences|
        # We want to MAXIMIZE this, so loss = -hamming
        hamming = torch.abs(pert_hash - orig_hash).sum(dim=-1).mean()
        total_loss = total_loss - hamming
        n_hashes += 1

    if n_hashes > 0:
        total_loss = total_loss / n_hashes

    return total_loss


# ═══════════════════════════════════════════
# Standard hash functions (for verification)
# ═══════════════════════════════════════════

def compute_phash_numpy(frame_bgr: np.ndarray) -> int:
    """Compute standard pHash for a BGR frame.

    Returns:
        64-bit hash as integer.
    """
    # Resize to 32x32, grayscale
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    resized = cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float64)

    # DCT
    dct = cv2.dct(resized)

    # Take top-left 8x8
    low_freq = dct[:8, :8].flatten()

    # Threshold by median (exclude DC)
    low_freq_no_dc = low_freq[1:]
    median = np.median(low_freq_no_dc)
    bits = (low_freq_no_dc > median).astype(np.uint8)

    # Pack into integer
    hash_val = 0
    for bit in bits:
        hash_val = (hash_val << 1) | int(bit)

    return hash_val


def compute_dhash_numpy(frame_bgr: np.ndarray) -> int:
    """Compute standard dHash for a BGR frame.

    Returns:
        64-bit hash as integer.
    """
    # Resize to 9x8, grayscale
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    resized = cv2.resize(gray, (9, 8), interpolation=cv2.INTER_AREA)

    # Compare adjacent horizontal pixels
    diff = resized[:, 1:] > resized[:, :-1]  # (8, 8) bool

    # Pack into integer
    hash_val = 0
    for bit in diff.flatten():
        hash_val = (hash_val << 1) | int(bit)

    return hash_val


def hamming_distance(hash1: int, hash2: int) -> int:
    """Compute Hamming distance between two hashes."""
    return bin(hash1 ^ hash2).count("1")


def compute_hash_metrics(
    original_frames: List[np.ndarray],
    perturbed_frames: List[np.ndarray],
) -> Dict[str, float]:
    """Compute hash metrics between original and perturbed frames.

    Args:
        original_frames: List of original BGR frames.
        perturbed_frames: List of perturbed BGR frames.

    Returns:
        Dict with hash distance metrics.
    """
    n = min(len(original_frames), len(perturbed_frames))
    if n == 0:
        return {}

    phash_distances = []
    dhash_distances = []

    for i in range(n):
        orig_phash = compute_phash_numpy(original_frames[i])
        pert_phash = compute_phash_numpy(perturbed_frames[i])
        phash_distances.append(hamming_distance(orig_phash, pert_phash))

        orig_dhash = compute_dhash_numpy(original_frames[i])
        pert_dhash = compute_dhash_numpy(perturbed_frames[i])
        dhash_distances.append(hamming_distance(orig_dhash, pert_dhash))

    max_bits = 63  # pHash uses 63 bits (64 minus DC)

    return {
        "phash_hamming_avg": sum(phash_distances) / len(phash_distances),
        "phash_hamming_max": max(phash_distances),
        "dhash_hamming_avg": sum(dhash_distances) / len(dhash_distances),
        "dhash_hamming_max": max(dhash_distances),
        "phash_bits_changed_pct": (sum(phash_distances) / len(phash_distances)) / max_bits * 100,
        "dhash_bits_changed_pct": (sum(dhash_distances) / len(dhash_distances)) / 64 * 100,
    }
