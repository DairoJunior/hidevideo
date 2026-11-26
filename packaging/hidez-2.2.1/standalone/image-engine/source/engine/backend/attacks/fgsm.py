"""Fast Gradient Sign Method (FGSM) attack."""

import torch

from backend.attacks.base_attack import BaseAttack


class FGSM(BaseAttack):
    """Single-step FGSM attack.

    Fast but less effective than PGD. Good for preview mode.
    """

    def perturb(
        self,
        images: torch.Tensor,
        loss_fn=None,
        **kwargs,
    ) -> torch.Tensor:
        """Apply FGSM perturbation.

        Args:
            images: (B, 3, H, W) tensor in [0, 1].
            loss_fn: Callable that takes images and returns a scalar loss.
                     The attack will maximize this loss.

        Returns:
            (B, 3, H, W) perturbed tensor.
        """
        if loss_fn is None:
            raise ValueError("loss_fn is required for FGSM attack")

        images = images.clone().detach().to(self.device)
        images.requires_grad_(True)

        # Forward pass
        loss = loss_fn(images, **kwargs)
        loss.backward()

        # Get gradient sign
        grad_sign = images.grad.data.sign()

        # Apply perturbation
        perturbation = self.eps * grad_sign
        perturbed = self._clamp_perturbation(perturbation, images.detach())

        return perturbed.detach()
