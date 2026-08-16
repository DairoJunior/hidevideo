"""Hubla webhook application service."""

from __future__ import annotations

import hashlib

from backend.billing.hubla import HublaSettings, authenticate_webhook, parse_webhook
from backend.billing.hubla_repository import PostgresHublaRepository


class HublaWebhookService:
    def __init__(self, repository, settings: HublaSettings):
        self.repository = repository
        self.settings = settings

    @classmethod
    def from_database(cls, database, settings: HublaSettings):
        return cls(PostgresHublaRepository(database), settings)

    def handle(self, *, body: bytes, token: str, idempotency_key: str):
        authenticate_webhook(self.settings.webhook_token, token, idempotency_key)
        event = parse_webhook(body, self.settings.product_plans)
        return self.repository.process(
            provider_event_id=idempotency_key,
            payload_hash=hashlib.sha256(body).hexdigest(),
            event=event,
        )
