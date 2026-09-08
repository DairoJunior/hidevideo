"""Differentiable JPEG simulation for compression-robust adversarial perturbations.

Implements Expectation over Transformation (EOT): during PGD optimization,
simulate JPEG compression so gradients "learn" perturbations that survive
the lossy compression pipelines used by all major platforms.

Uses DCT via torch.fft and a straight-through estimator for rounding.
"""

import math
import random

import torch
import torch.nn.functional as F


# Standard JPEG luminance quantization table (quality=50 baseline)
JPEG_LUMA_QUANT_TABLE = torch.tensor([
    [16, 11, 10, 16, 24, 40, 51, 61],
    [12, 12, 14, 19, 26, 58, 60, 55],
    [14, 13, 16, 24, 40, 57, 69, 56],
    [14, 17, 22, 29, 51, 87, 80, 62],
    [18, 22, 37, 56, 68, 109, 103, 77],
    [24, 35, 55, 64, 81, 104, 113, 92],
    [49, 64, 78, 87, 103, 121, 120, 101],
    [72, 92, 95, 98, 112, 100, 103, 99],
], dtype=torch.float32)

# Standard JPEG chrominance quantization table
JPEG_CHROMA_QUANT_TABLE = torch.tensor([
    [17, 18, 24, 47, 99, 99, 99, 99],
    [18, 21, 26, 66, 99, 99, 99, 99],
    [24, 26, 56, 99, 99, 99, 99, 99],
    [47, 66, 99, 99, 99, 99, 99, 99],
    [99, 99, 99, 99, 99, 99, 99, 99],
    [99, 99, 99, 99, 99, 99, 99, 99],
    [99, 99, 99, 99, 99, 99, 99, 99],
    [99, 99, 99, 99, 99, 99, 99, 99],
], dtype=torch.float32)


class _STERound(torch.autograd.Function):
    """Straight-through estimator for rounding.

    Forward: applies torch.round()
    Backward: passes gradient through unchanged (identity)
    """

    @staticmethod
    def forward(ctx, x):
        return torch.round(x)

    @staticmethod
    def backward(ctx, grad_output):
        return grad_output


def _ste_round(x: torch.Tensor) -> torch.Tensor:
    """Round with straight-through gradient estimator."""
    return _STERound.apply(x)


def _scale_quant_table(base_table: torch.Tensor, quality: int) -> torch.Tensor:
    """Scale quantization table by JPEG quality factor."""
    if quality <= 0:
        quality = 1
    if quality > 100:
        quality = 100

    if quality < 50:
        scale = 5000 / quality
    else:
        scale = 200 - quality * 2

    table = torch.floor((base_table * scale + 50) / 100)
    table = torch.clamp(table, min=1)
    return table


def _rgb_to_ycbcr(image: torch.Tensor) -> torch.Tensor:
    """Convert RGB [0,1] to YCbCr [0,1] (approximate).

    Args:
        image: (B, 3, H, W) tensor in [0, 1] RGB
    Returns:
        (B, 3, H, W) tensor in YCbCr space (shifted to [0, 1])
    """
    r, g, b = image[:, 0:1], image[:, 1:2], image[:, 2:3]

    y = 0.299 * r + 0.587 * g + 0.114 * b
    cb = -0.168736 * r - 0.331264 * g + 0.5 * b + 0.5
    cr = 0.5 * r - 0.418688 * g - 0.081312 * b + 0.5

    return torch.cat([y, cb, cr], dim=1)


def _ycbcr_to_rgb(image: torch.Tensor) -> torch.Tensor:
    """Convert YCbCr [0,1] back to RGB [0,1].

    Args:
        image: (B, 3, H, W) tensor in YCbCr space
    Returns:
        (B, 3, H, W) tensor in [0, 1] RGB
    """
    y, cb, cr = image[:, 0:1], image[:, 1:2], image[:, 2:3]

    cb = cb - 0.5
    cr = cr - 0.5

    r = y + 1.402 * cr
    g = y - 0.344136 * cb - 0.714136 * cr
    b = y + 1.772 * cb

    return torch.cat([r, g, b], dim=1)


def _dct_8x8(block: torch.Tensor) -> torch.Tensor:
    """Apply 2D DCT to 8x8 blocks using precomputed basis.

    Args:
        block: (..., 8, 8) tensor
    Returns:
        (..., 8, 8) DCT coefficients
    """
    # Build DCT-II basis matrix (8x8)
    n = 8
    basis = torch.zeros(n, n, device=block.device, dtype=block.dtype)
    for k in range(n):
        for i in range(n):
            if k == 0:
                basis[k, i] = 1.0 / math.sqrt(n)
            else:
                basis[k, i] = math.sqrt(2.0 / n) * math.cos(
                    math.pi * (2 * i + 1) * k / (2 * n)
                )

    # 2D DCT = basis @ block @ basis^T
    return basis @ block @ basis.T


def _idct_8x8(coeff: torch.Tensor) -> torch.Tensor:
    """Apply 2D inverse DCT to 8x8 blocks.

    Args:
        coeff: (..., 8, 8) DCT coefficients
    Returns:
        (..., 8, 8) spatial domain values
    """
    n = 8
    basis = torch.zeros(n, n, device=coeff.device, dtype=coeff.dtype)
    for k in range(n):
        for i in range(n):
            if k == 0:
                basis[k, i] = 1.0 / math.sqrt(n)
            else:
                basis[k, i] = math.sqrt(2.0 / n) * math.cos(
                    math.pi * (2 * i + 1) * k / (2 * n)
                )

    # Inverse: basis^T @ coeff @ basis
    return basis.T @ coeff @ basis


def jpeg_simulate(
    image: torch.Tensor,
    quality: int = 75,
) -> torch.Tensor:
    """Differentiable JPEG compression simulation.

    Simulates JPEG compression/decompression on a batch of images.
    Uses straight-through estimator for the rounding step to allow
    gradient flow.

    Args:
        image: (B, 3, H, W) tensor in [0, 1] RGB.
        quality: JPEG quality factor (1-100). Lower = more compression.

    Returns:
        (B, 3, H, W) tensor — the "JPEG-compressed" image in [0, 1] RGB.
    """
    B, C, H, W = image.shape
    device = image.device

    # Pad to multiple of 8
    pad_h = (8 - H % 8) % 8
    pad_w = (8 - W % 8) % 8
    if pad_h > 0 or pad_w > 0:
        image = F.pad(image, (0, pad_w, 0, pad_h), mode="reflect")

    _, _, Hp, Wp = image.shape

    # Convert RGB to YCbCr
    ycbcr = _rgb_to_ycbcr(image)

    # Scale quantization tables
    luma_q = _scale_quant_table(JPEG_LUMA_QUANT_TABLE, quality).to(device)
    chroma_q = _scale_quant_table(JPEG_CHROMA_QUANT_TABLE, quality).to(device)

    channels_out = []
    for ch in range(3):
        channel = ycbcr[:, ch:ch + 1]  # (B, 1, Hp, Wp)

        # Shift from [0,1] to [-0.5, 0.5] (like JPEG's -128 shift on 0-255)
        channel = channel - 0.5

        # Reshape into 8x8 blocks: (B, n_blocks_h, 8, n_blocks_w, 8)
        n_bh = Hp // 8
        n_bw = Wp // 8
        blocks = channel.reshape(B, 1, n_bh, 8, n_bw, 8)
        blocks = blocks.permute(0, 1, 2, 4, 3, 5)  # (B, 1, n_bh, n_bw, 8, 8)
        blocks = blocks.reshape(-1, 8, 8)  # (B*n_bh*n_bw, 8, 8)

        # DCT
        dct_coeffs = _dct_8x8(blocks)

        # Quantize
        q_table = luma_q if ch == 0 else chroma_q
        q_table = q_table.unsqueeze(0)  # (1, 8, 8)
        quantized = _ste_round(dct_coeffs / q_table) * q_table

        # Inverse DCT
        spatial = _idct_8x8(quantized)

        # Reshape back
        spatial = spatial.reshape(B, 1, n_bh, n_bw, 8, 8)
        spatial = spatial.permute(0, 1, 2, 4, 3, 5)  # (B, 1, n_bh, 8, n_bw, 8)
        spatial = spatial.reshape(B, 1, Hp, Wp)

        # Shift back
        spatial = spatial + 0.5

        channels_out.append(spatial)

    ycbcr_out = torch.cat(channels_out, dim=1)

    # Convert back to RGB
    rgb_out = _ycbcr_to_rgb(ycbcr_out)

    # Remove padding
    if pad_h > 0 or pad_w > 0:
        rgb_out = rgb_out[:, :, :H, :W]

    return torch.clamp(rgb_out, 0.0, 1.0)


def apply_compression_transform(
    images: torch.Tensor,
    quality_range: tuple = (50, 95),
) -> torch.Tensor:
    """Apply random JPEG simulation for EOT during PGD.

    Randomly selects a JPEG quality from the range and simulates
    compression. Used in PGD loop to make perturbations robust.

    Args:
        images: (B, 3, H, W) tensor in [0, 1].
        quality_range: (min_quality, max_quality) tuple.

    Returns:
        (B, 3, H, W) "compressed" tensor.
    """
    quality = random.randint(quality_range[0], quality_range[1])
    return jpeg_simulate(images, quality=quality)
