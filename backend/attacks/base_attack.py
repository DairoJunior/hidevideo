"""Abstract base class for adversarial attacks."""

from abc import ABC, abstractmethod
from typing import Any, Dict

import torch


class BaseAttack(ABC):
    """Base class for all adversarial attacks.

    All attacks operate on batched tensors in [0, 1] range
    and return perturbed tensors clamped to [0, 1].
    """

    def __init__(
        self,
        eps: float = 4 / 255,
        device: torch.device = None,
    ):
        self.eps = eps
        if device is None:
            from backend.core.device import get_device
            device = get_device()
        self.device = device

    @abstractmethod
    def perturb(
        self,
        images: torch.Tensor,
        **kwargs,
    ) -> torch.Tensor:
        """Generate adversarial perturbation.

        Args:
            images: (B, 3, H, W) tensor in [0, 1] range.

        Returns:
            (B, 3, H, W) perturbed tensor in [0, 1] range.
        """
        pass

    def _clamp_perturbation(
        self,
        perturbation: torch.Tensor,
        original: torch.Tensor,
    ) -> torch.Tensor:
        """Clamp perturbation to L-inf ball and ensure valid image range."""
        perturbation = torch.clamp(perturbation, -self.eps, self.eps)
        perturbed = original + perturbation
        perturbed = torch.clamp(perturbed, 0.0, 1.0)
        return perturbed
