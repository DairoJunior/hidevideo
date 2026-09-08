"""Device detection with CUDA/MPS support and CPU fallback."""

import logging
import torch

logger = logging.getLogger(__name__)

_device = None


def _mps_smoke_test() -> bool:
    """Run a small computation on MPS to verify it actually works."""
    try:
        a = torch.randn(64, 64, device="mps")
        b = torch.randn(64, 64, device="mps")
        c = a @ b
        c.sum().item()  # Force sync
        del a, b, c
        torch.mps.empty_cache()
        return True
    except Exception as e:
        logger.warning(f"MPS smoke test failed: {e}")
        return False


def get_device() -> torch.device:
    """Detect the best available compute device.

    Priority: CUDA (NVIDIA) -> MPS (Apple Silicon) -> CPU
    Includes a runtime smoke test for MPS to handle macOS compatibility issues.
    """
    global _device
    if _device is not None:
        return _device

    if torch.cuda.is_available():
        _device = torch.device("cuda")
        logger.info("Using CUDA (NVIDIA GPU)")
    elif (
        hasattr(torch.backends, "mps")
        and torch.backends.mps.is_available()
        and torch.backends.mps.is_built()
    ):
        if _mps_smoke_test():
            _device = torch.device("mps")
            logger.info("Using MPS (Apple Silicon GPU)")
        else:
            _device = torch.device("cpu")
            logger.info("MPS available but smoke test failed, falling back to CPU")
    else:
        _device = torch.device("cpu")
        logger.info("Using CPU")

    return _device


_amp_supported = None


def supports_amp() -> bool:
    """Check if automatic mixed precision is supported on the current device."""
    global _amp_supported
    if _amp_supported is not None:
        return _amp_supported

    device = get_device()
    if device.type == "cuda":
        _amp_supported = True
    elif device.type == "mps":
        try:
            with torch.autocast(device_type="mps", enabled=True):
                a = torch.randn(4, 4, device="mps")
                _ = (a @ a).sum().item()
            _amp_supported = True
            logger.info("AMP supported on MPS")
        except Exception:
            _amp_supported = False
            logger.info("AMP not supported on MPS, using float32")
    else:
        _amp_supported = False

    return _amp_supported


def empty_cache():
    """Clear device cache to free memory."""
    device = get_device()
    if device.type == "mps":
        torch.mps.empty_cache()
    elif device.type == "cuda":
        torch.cuda.empty_cache()
