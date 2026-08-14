"""PostgreSQL persistence for short-lived desktop authorization and sessions."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, func, insert, or_, select, update

from backend.persistence.models import desktop_authorizations, desktop_sessions


def _record(row):
    return dict(row) if row is not None else None


class DesktopSessionRepository:
    def __init__(self, database):
        self._database = database

    def create_authorization(self, **values):
        max_pending = max(1, min(int(values.pop("max_pending", 5)), 20))
        now = values["created_at"]
        user_id = values["user_id"]
        with self._database.get_session() as session:
            session.execute(select(func.pg_advisory_xact_lock(884214)))
            session.execute(delete(desktop_authorizations).where(or_(
                desktop_authorizations.c.expires_at <= now,
                desktop_authorizations.c.state != "pending",
            )))
            pending = session.execute(select(func.count()).select_from(
                desktop_authorizations
            ).where(
                desktop_authorizations.c.user_id == user_id,
                desktop_authorizations.c.state == "pending",
                desktop_authorizations.c.expires_at > now,
            )).scalar_one()
            if int(pending) >= max_pending:
                raise ValueError("too_many_pending_authorizations")
            row = session.execute(
                insert(desktop_authorizations).values(**values).returning(desktop_authorizations)
            ).mappings().first()
            return _record(row)

    def get_authorization(self, code_hash, now):
        with self._database.get_session() as session:
            row = session.execute(select(desktop_authorizations).where(
                desktop_authorizations.c.code_hash == code_hash,
                desktop_authorizations.c.state == "pending",
                desktop_authorizations.c.consumed_at.is_(None),
                desktop_authorizations.c.expires_at > now,
            )).mappings().first()
            return _record(row)

    def consume_authorization(self, code_hash, now):
        with self._database.get_session() as session:
            row = session.execute(update(desktop_authorizations).where(
                desktop_authorizations.c.code_hash == code_hash,
                desktop_authorizations.c.state == "pending",
                desktop_authorizations.c.consumed_at.is_(None),
                desktop_authorizations.c.expires_at > now,
            ).values(state="consumed", consumed_at=now).returning(desktop_authorizations)).mappings().first()
            return _record(row)

    def create_session(self, **values):
        max_active = max(1, min(int(values.pop("max_active", 5)), 20))
        now = values["created_at"]
        user_id = values["user_id"]
        with self._database.get_session() as session:
            session.execute(select(func.pg_advisory_xact_lock(884215)))
            session.execute(update(desktop_sessions).where(
                desktop_sessions.c.state == "active",
                desktop_sessions.c.expires_at <= now,
            ).values(state="expired"))
            active = session.execute(select(func.count()).select_from(desktop_sessions).where(
                desktop_sessions.c.user_id == user_id,
                desktop_sessions.c.state == "active",
                desktop_sessions.c.revoked_at.is_(None),
                desktop_sessions.c.expires_at > now,
            )).scalar_one()
            if int(active) >= max_active:
                raise ValueError("too_many_active_desktop_sessions")
            row = session.execute(
                insert(desktop_sessions).values(**values).returning(desktop_sessions)
            ).mappings().first()
            return _record(row)

    def get_session(self, session_id, user_id=None):
        conditions = [desktop_sessions.c.id == uuid.UUID(session_id)]
        if user_id is not None:
            conditions.append(desktop_sessions.c.user_id == uuid.UUID(user_id))
        with self._database.get_session() as session:
            return _record(session.execute(
                select(desktop_sessions).where(*conditions)
            ).mappings().first())

    def rotate_refresh(self, session_id, current_hash, replacement_hash, expires_at, now):
        history = desktop_sessions.c.refresh_history.op("||")(
            [current_hash]
        )
        with self._database.get_session() as session:
            row = session.execute(update(desktop_sessions).where(
                desktop_sessions.c.id == uuid.UUID(session_id),
                desktop_sessions.c.refresh_token_hash == current_hash,
                desktop_sessions.c.state == "active",
                desktop_sessions.c.revoked_at.is_(None),
                desktop_sessions.c.expires_at > now,
                desktop_sessions.c.refresh_count < 256,
            ).values(
                refresh_token_hash=replacement_hash,
                refresh_history=history,
                refresh_count=desktop_sessions.c.refresh_count + 1,
                expires_at=expires_at,
                last_used_at=now,
            ).returning(desktop_sessions)).mappings().first()
            return _record(row)

    def find_refresh(self, token_hash):
        with self._database.get_session() as session:
            row = session.execute(select(desktop_sessions).where(
                (desktop_sessions.c.refresh_token_hash == token_hash)
                | desktop_sessions.c.refresh_history.contains([token_hash])
            )).mappings().first()
            return _record(row)

    def revoke_refresh_family(self, family_id, reason):
        now = datetime.now(timezone.utc)
        with self._database.get_session() as session:
            row = session.execute(update(desktop_sessions).where(
                desktop_sessions.c.family_id == uuid.UUID(family_id),
                desktop_sessions.c.revoked_at.is_(None),
            ).values(
                state="revoked", revoked_at=now, revoked_reason=reason
            ).returning(desktop_sessions)).mappings().first()
            return _record(row)

    def revoke_session(self, session_id, user_id, reason="logout"):
        now = datetime.now(timezone.utc)
        with self._database.get_session() as session:
            row = session.execute(update(desktop_sessions).where(
                desktop_sessions.c.id == uuid.UUID(session_id),
                desktop_sessions.c.user_id == uuid.UUID(user_id),
                desktop_sessions.c.revoked_at.is_(None),
            ).values(state="revoked", revoked_at=now, revoked_reason=reason).returning(desktop_sessions)).mappings().first()
            return _record(row)

    def list_user_sessions(self, user_id):
        with self._database.get_session() as session:
            rows = session.execute(select(desktop_sessions).where(
                desktop_sessions.c.user_id == uuid.UUID(user_id)
            ).order_by(desktop_sessions.c.created_at.desc()).limit(50)).mappings().all()
            return [_record(row) for row in rows]
