"""Projected Gradient Descent (PGD) attack."""

import torch

from backend.attacks.base_attack import BaseAttack


class PGD(BaseAttack):
    """Iterative PGD attack with L-inf constraint.

    Stronger and more reliable than FGSM. Use for final export quality.
    """

    def __init__(
        self,
        eps: float = 4 / 255,
        alpha: float = 1 / 255,
        steps: int = 10,
        random_start: bool = True,
        device: torch.device = None,
    ):
        super().__init__(eps=eps, device=device)
        self.alpha = alpha
        self.steps = steps
        self.random_start = random_start

    def perturb(
        self,
        images: torch.Tensor,
        loss_fn=None,
        **kwargs,
    ) -> torch.Tensor:
        """Apply PGD perturbation.

        Args:
            images: (B, 3, H, W) tensor in [0, 1].
            loss_fn: Callable that takes images and returns a scalar loss.
                     The attack will maximize this loss.

        Returns:
            (B, 3, H, W) perturbed tensor.
        """
        if loss_fn is None:
            raise ValueError("loss_fn is required for PGD attack")

        original = images.clone().detach().to(self.device)

        # Initialize perturbation
        if self.random_start:
            delta = torch.empty_like(original).uniform_(-self.eps, self.eps)
            delta = torch.clamp(original + delta, 0.0, 1.0) - original
        else:
            delta = torch.zeros_like(original)

        for step in range(self.steps):
            delta.requires_grad_(True)
            perturbed = original + delta

            # Forward pass and compute loss
            loss = loss_fn(perturbed, **kwargs)
            loss.backward()

            # Update perturbation
            grad_sign = delta.grad.data.sign()
            delta = delta.detach() + self.alpha * grad_sign

            # Project back to L-inf ball
            delta = torch.clamp(delta, -self.eps, self.eps)

            # Ensure valid image range
            delta = torch.clamp(original + delta, 0.0, 1.0) - original

        return (original + delta).detach()
