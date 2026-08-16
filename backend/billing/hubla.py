"""Strict Hubla Webhooks v2 authentication and payload normalization."""

from __future__ import annotations

import json
import hashlib
import os
import secrets
from dataclasses import dataclass
from datetime import datetime
from typing import Mapping, Optional


MAX_WEBHOOK_BYTES = 128 * 1024
SUPPORTED_EVENTS = frozenset(
    {
        "subscription.created",
        "subscription.activated",
        "subscription.expiring",
        "subscription.deactivated",
        "subscription.renewal_disabled",
        "subscription.renewal_enabled",
    }
)


@dataclass(frozen=True)
class HublaSettings:
    webhook_token: str
    product_plans: Mapping[str, str]

    @classmethod
    def from_env(cls) -> "HublaSettings":
        token = os.environ.get("HUBLA_WEBHOOK_TOKEN", "").strip()
        if len(token) < 32:
            raise RuntimeError("HUBLA_WEBHOOK_TOKEN must be configured securely")
        product_plans = {
            os.environ.get("HUBLA_PRODUCT_ESSENTIAL", "").strip(): "essential",
            os.environ.get("HUBLA_PRODUCT_PROFESSIONAL", "").strip(): "professional",
            os.environ.get("HUBLA_PRODUCT_SCALE", "").strip(): "scale",
        }
        product_plans.pop("", None)
        if len(product_plans) != 3:
            raise RuntimeError("All HUBLA_PRODUCT_* mappings must be configured uniquely")
        return cls(token, product_plans)

    def plan_for_product(self, product_id: str) -> str:
        try:
            return self.product_plans[product_id]
        except KeyError as exc:
            raise ValueError("unknown_product") from exc


@dataclass(frozen=True)
class HublaEvent:
    event_id: str
    event_type: str
    plan_slug: str
    external_subscription_id: str
    external_customer_id: Optional[str]
    customer_email: Optional[str]
    status: str
    auto_renew: bool
    provider_version: int
    occurred_at: datetime
    activated_at: Optional[datetime]
    credits: int
    checkout_reference_hash: Optional[str]


def authenticate_webhook(expected_token: str, received_token: str, idempotency_key: str) -> None:
    if not expected_token or not received_token or not secrets.compare_digest(
        expected_token.encode("utf-8"), received_token.encode("utf-8")
    ):
        raise ValueError("invalid_authentication")
    if not idempotency_key or len(idempotency_key) > 128 or not idempotency_key.isprintable():
        raise ValueError("invalid_idempotency")


def checkout_reference_hash(reference: str) -> str:
    if len(reference) != 43 or any(
        character not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
        for character in reference
    ):
        raise ValueError("invalid_checkout_reference")
    return hashlib.sha256(reference.encode("ascii")).hexdigest()


def _required_text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"invalid_{field}")
    return value.strip()


def _timestamp(value: object, field: str) -> datetime:
    raw = _required_text(value, field)
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"invalid_{field}") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"invalid_{field}")
    return parsed


def parse_webhook(body: bytes, product_plans: Mapping[str, str]) -> HublaEvent:
    if len(body) > MAX_WEBHOOK_BYTES:
        raise ValueError("payload_too_large")
    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid_json") from exc
    if not isinstance(payload, dict):
        raise ValueError("invalid_payload")
    if payload.get("version") != "2.0.0":
        raise ValueError("unsupported_version")
    event_type = _required_text(payload.get("type"), "event_type")
    if event_type not in SUPPORTED_EVENTS:
        raise ValueError("unsupported_event")
    event = payload.get("event")
    if not isinstance(event, dict):
        raise ValueError("invalid_event")
    product = event.get("product")
    subscription = event.get("subscription")
    user = event.get("user") or {}
    if not isinstance(product, dict) or not isinstance(subscription, dict) or not isinstance(user, dict):
        raise ValueError("invalid_event")
    product_id = _required_text(product.get("id"), "product_id")
    try:
        plan_slug = product_plans[product_id]
    except KeyError as exc:
        raise ValueError("unknown_product") from exc
    subscription_id = _required_text(subscription.get("id"), "subscription_id")
    provider_version = subscription.get("version")
    if not isinstance(provider_version, int) or isinstance(provider_version, bool) or provider_version < 0:
        raise ValueError("invalid_subscription_version")
    occurred_at = _timestamp(subscription.get("modifiedAt"), "modified_at")
    activated_at = (
        _timestamp(subscription.get("activatedAt"), "activated_at")
        if subscription.get("activatedAt")
        else None
    )
    credits = subscription.get("credits", 0)
    if not isinstance(credits, int) or isinstance(credits, bool) or credits < 0:
        raise ValueError("invalid_credits")
    status = str(subscription.get("status") or "incomplete").lower()
    if event_type == "subscription.created":
        status = "incomplete"
    elif event_type == "subscription.deactivated":
        status = "inactive"
    elif event_type == "subscription.renewal_disabled" and status == "active":
        status = "cancelled"
    elif status not in {"active", "inactive"}:
        raise ValueError("invalid_subscription_status")
    customer_email = user.get("email")
    if customer_email is not None:
        customer_email = _required_text(customer_email, "customer_email").casefold()
    customer_id = subscription.get("payerId") or user.get("id")
    if customer_id is not None:
        customer_id = _required_text(customer_id, "customer_id")
    checkout_hash = None
    first_payment = subscription.get("firstPaymentSession") or {}
    if not isinstance(first_payment, dict):
        raise ValueError("invalid_first_payment_session")
    utm = first_payment.get("utm") or {}
    if not isinstance(utm, dict):
        raise ValueError("invalid_utm")
    content = utm.get("content")
    if isinstance(content, str) and content.startswith("hv_"):
        checkout_hash = checkout_reference_hash(content[3:])
    return HublaEvent(
        event_id=f"{subscription_id}:{provider_version}:{event_type}",
        event_type=event_type,
        plan_slug=plan_slug,
        external_subscription_id=subscription_id,
        external_customer_id=customer_id,
        customer_email=customer_email,
        status=status,
        auto_renew=bool(subscription.get("autoRenew", False)),
        provider_version=provider_version,
        occurred_at=occurred_at,
        activated_at=activated_at,
        credits=credits,
        checkout_reference_hash=checkout_hash,
    )


def should_apply_event(current_version: Optional[int], incoming_version: int) -> bool:
    return current_version is None or incoming_version > current_version
