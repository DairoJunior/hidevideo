"""Transactional PostgreSQL projection for authenticated Hubla events."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from backend.billing.hubla import HublaEvent, should_apply_event
from backend.persistence.models import (
    billing_checkout_links,
    billing_events,
    subscriptions,
)


class PostgresHublaRepository:
    def __init__(self, database):
        self.database = database

    def process(self, *, provider_event_id: str, payload_hash: str, event: HublaEvent):
        with self.database.get_session() as session:
            inserted = session.execute(
                pg_insert(billing_events)
                .values(
                    provider="hubla",
                    provider_event_id=provider_event_id,
                    event_type=event.event_type,
                    payload_hash=payload_hash,
                    occurred_at=event.occurred_at,
                    state="received",
                )
                .on_conflict_do_nothing(
                    index_elements=[billing_events.c.provider, billing_events.c.provider_event_id]
                )
                .returning(billing_events.c.id)
            ).scalar_one_or_none()
            if inserted is None:
                return {"state": "duplicate"}

            current = session.execute(
                select(subscriptions)
                .where(
                    subscriptions.c.provider == "hubla",
                    subscriptions.c.external_subscription_id == event.external_subscription_id,
                )
                .with_for_update()
            ).mappings().one_or_none()
            if current and not should_apply_event(current["provider_version"], event.provider_version):
                self._finish(session, inserted, "ignored")
                return {"state": "stale"}

            user_id = current["user_id"] if current else self._consume_link(session, event)
            if user_id is None:
                self._finish(session, inserted, "failed", "checkout_link_required")
                return {"state": "unlinked"}

            period_start = event.activated_at or event.occurred_at
            period_end = period_start + timedelta(days=max(event.credits, 1))
            values = {
                "user_id": user_id,
                "plan_slug": event.plan_slug,
                "provider": "hubla",
                "external_subscription_id": event.external_subscription_id,
                "external_customer_id": event.external_customer_id,
                "status": event.status,
                "current_period_start": period_start,
                "current_period_end": period_end,
                "cancel_at_period_end": not event.auto_renew,
                "last_event_at": event.occurred_at,
                "provider_version": event.provider_version,
            }
            if current:
                session.execute(
                    update(subscriptions).where(subscriptions.c.id == current["id"]).values(**values)
                )
            else:
                session.execute(
                    pg_insert(subscriptions).values(id=uuid.uuid4(), **values)
                )
            self._finish(session, inserted, "processed")
            return {"state": "processed"}

    @staticmethod
    def _consume_link(session, event: HublaEvent):
        if event.checkout_reference_hash is None:
            return None
        link = session.execute(
            select(billing_checkout_links)
            .where(
                billing_checkout_links.c.token_hash == event.checkout_reference_hash,
                billing_checkout_links.c.plan_slug == event.plan_slug,
                billing_checkout_links.c.consumed_at.is_(None),
                billing_checkout_links.c.expires_at > event.occurred_at,
            )
            .with_for_update()
        ).mappings().one_or_none()
        if link is None:
            return None
        session.execute(
            update(billing_checkout_links)
            .where(
                billing_checkout_links.c.id == link["id"],
                billing_checkout_links.c.consumed_at.is_(None),
            )
            .values(consumed_at=event.occurred_at)
        )
        return link["user_id"]

    @staticmethod
    def _finish(session, event_id, state, error_summary=None):
        session.execute(
            update(billing_events)
            .where(billing_events.c.id == event_id)
            .values(
                state=state,
                processed_at=datetime.now(timezone.utc),
                error_summary=error_summary,
            )
        )
