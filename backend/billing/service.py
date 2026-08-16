"""Quota policy and orchestration primitives."""

from dataclasses import dataclass
from typing import Optional

from backend.billing.catalog import PLANS


@dataclass(frozen=True)
class QuotaDecision:
    allowed: bool
    used: int
    limit: Optional[int]
    remaining: Optional[int]


def quota_decision(plan_slug: str, media_kind: str, used: int) -> QuotaDecision:
    if media_kind not in {"video", "image"}:
        raise ValueError("Unsupported billable media kind")
    if used < 0:
        raise ValueError("Usage cannot be negative")
    try:
        plan = PLANS[plan_slug]
    except KeyError as exc:
        raise ValueError("Unknown billing plan") from exc
    limit = plan.video_limit if media_kind == "video" else plan.image_limit
    if limit is None:
        return QuotaDecision(True, used, None, None)
    remaining = max(0, limit - used)
    return QuotaDecision(used < limit, used, limit, remaining)
