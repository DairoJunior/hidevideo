"""Embedding diversity loss for anti-clustering defense.

Maximizes cosine distance between perturbed and original frame embeddings,
countering Google's embedding-based clustering and label propagation pipeline.

Also provides inter-frame diversity to prevent perturbed frames from forming
a detectable cluster themselves.
"""

import torch
import torch.nn.functional as F


def compute_embedding_diversity_loss(
    perturbed_features: torch.Tensor,
    original_features: torch.Tensor,
) -> torch.Tensor:
    """Compute loss that maximizes embedding distance from original.

    Minimizing this loss pushes the perturbed embedding away from
    the original in cosine space.

    Args:
        perturbed_features: (B, D) normalized feature vectors of perturbed images.
        original_features: (B, D) or (1, D) normalized feature vectors of originals.

    Returns:
        Scalar loss (lower = more diverse from original).
    """
    # Normalize
    perturbed_norm = F.normalize(perturbed_features, p=2, dim=-1)
    original_norm = F.normalize(original_features, p=2, dim=-1)

    # Cosine similarity: minimize this to push embeddings apart
    similarity = (perturbed_norm * original_norm).sum(dim=-1)

    return similarity.mean()


def compute_inter_frame_diversity(
    embeddings: torch.Tensor,
) -> torch.Tensor:
    """Compute loss that encourages diversity among perturbed frames.

    Prevents all perturbed frames from collapsing to the same embedding,
    which would make them easy to detect as a cluster.

    Args:
        embeddings: (B, D) normalized feature vectors.

    Returns:
        Scalar loss (lower = more diverse among frames).
    """
    if embeddings.shape[0] < 2:
        return torch.tensor(0.0, device=embeddings.device)

    normed = F.normalize(embeddings, p=2, dim=-1)
    sim_matrix = normed @ normed.T

    # Zero out diagonal (self-similarity)
    mask = ~torch.eye(sim_matrix.shape[0], dtype=torch.bool, device=sim_matrix.device)
    inter_sim = sim_matrix[mask].mean()

    return inter_sim


def compute_combined_diversity_loss(
    perturbed_features: torch.Tensor,
    original_features: torch.Tensor,
    inter_frame_weight: float = 0.3,
) -> torch.Tensor:
    """Combined diversity loss: distance from original + inter-frame diversity.

    Args:
        perturbed_features: (B, D) perturbed embeddings.
        original_features: (B, D) or (1, D) original embeddings.
        inter_frame_weight: Weight for inter-frame diversity term.

    Returns:
        Scalar loss.
    """
    dist_loss = compute_embedding_diversity_loss(perturbed_features, original_features)

    if perturbed_features.shape[0] > 1:
        inter_loss = compute_inter_frame_diversity(perturbed_features)
        return dist_loss + inter_frame_weight * inter_loss

    return dist_loss


def compute_embedding_distance_metrics(
    original_features: torch.Tensor,
    perturbed_features: torch.Tensor,
) -> dict:
    """Compute embedding distance metrics for verification results.

    Args:
        original_features: (N, D) original frame embeddings.
        perturbed_features: (N, D) perturbed frame embeddings.

    Returns:
        Dict with cosine distance metrics.
    """
    with torch.no_grad():
        orig_norm = F.normalize(original_features, p=2, dim=-1)
        pert_norm = F.normalize(perturbed_features, p=2, dim=-1)

        # Per-frame cosine distance (1 - similarity)
        similarities = (orig_norm * pert_norm).sum(dim=-1)
        distances = 1.0 - similarities

        return {
            "avg_cosine_distance": distances.mean().item(),
            "max_cosine_distance": distances.max().item(),
            "min_cosine_distance": distances.min().item(),
            "avg_cosine_similarity": similarities.mean().item(),
        }
