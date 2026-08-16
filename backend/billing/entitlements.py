"""Pure entitlement policy shared by API and workers."""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass(frozen=True)
class SubscriptionSnapshot:
    plan_slug: str
    status: str
    period_start: datetime
    period_end: datetime


@dataclass(frozen=True)
class OverrideSnapshot:
    plan_slug: str
    starts_at: datetime
    expires_at: datetime


@dataclass(frozen=True)
class EntitlementDecision:
    allowed: bool
    reason: str
    plan_slug: Optional[str] = None


def evaluate_entitlement(
    subscription: Optional[SubscriptionSnapshot],
    override: Optional[OverrideSnapshot],
    now: datetime,
) -> EntitlementDecision:
    if override and override.starts_at <= now < override.expires_at:
        return EntitlementDecision(True, "override", override.plan_slug)
    if subscription is None:
        return EntitlementDecision(False, "subscription_required")
    if subscription.status not in {"active", "cancelled"}:
        return EntitlementDecision(False, "subscription_inactive", subscription.plan_slug)
    if not (subscription.period_start <= now < subscription.period_end):
        return EntitlementDecision(False, "subscription_expired", subscription.plan_slug)
    return EntitlementDecision(True, "subscription_active", subscription.plan_slug)
