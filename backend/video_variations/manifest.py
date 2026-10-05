"""Resolve a persisted, deterministic variation plan for one source video."""

import random

from .catalog import CATALOG, CATALOG_BY_ID


def resolve_manifest(mode: str, template_ids: list, count: int, root_seed: int) -> list:
    """Return ordered variation entries without touching global random state."""
    if mode == "none":
        return []

    rng = random.Random(root_seed)
    if mode == "manual":
        profiles = [CATALOG_BY_ID[template_id] for template_id in template_ids]
    elif mode == "automatic":
        profiles = rng.sample(CATALOG, k=count)
    else:
        raise ValueError("unknown variation mode")

    return [
        {
            "index": index,
            "artifact_id": f"var{index:02d}",
            "template_id": profile.id,
            "label": profile.label,
            "seed": rng.getrandbits(63),
            "state": "pending",
        }
        for index, profile in enumerate(profiles, start=1)
    ]
