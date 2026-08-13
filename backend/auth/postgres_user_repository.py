"""PostgreSQL-backed users and module permissions."""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from typing import List, Optional

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError

from backend.auth.models import User
from backend.auth.user_repository import UserRepository
from backend.persistence.database import Database
from backend.persistence.models import user_module_permissions, users


def _cipher() -> Fernet:
    key = os.environ.get("TOTP_ENCRYPTION_KEY", "").strip()
    if not key:
        raise RuntimeError("TOTP_ENCRYPTION_KEY is required for TOTP secrets")
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, TypeError) as exc:
        raise RuntimeError("TOTP_ENCRYPTION_KEY must be a valid Fernet key") from exc


def _encrypt_totp(secret: Optional[str]) -> Optional[bytes]:
    return _cipher().encrypt(secret.encode("utf-8")) if secret else None


def _decrypt_totp(value: Optional[bytes]) -> Optional[str]:
    if not value:
        return None
    try:
        return _cipher().decrypt(bytes(value)).decode("utf-8")
    except InvalidToken as exc:
        raise RuntimeError("Unable to decrypt stored TOTP secret") from exc


def _as_uuid(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError as exc:
        raise ValueError(f"Invalid user UUID: {value}") from exc


def _to_user(row, modules=()) -> User:
    mapping = row._mapping if hasattr(row, "_mapping") else row
    created_at = mapping["created_at"]
    return User(
        id=str(mapping["id"]),
        username=mapping["username"],
        password_hash=mapping["password_hash"],
        role=mapping["role"],
        created_at=created_at.isoformat() if hasattr(created_at, "isoformat") else str(created_at),
        active=mapping["active"],
        totp_secret=_decrypt_totp(mapping.get("totp_secret_encrypted")),
        totp_enabled=mapping["totp_enabled"],
        allowed_modules=list(modules),
    )


class PostgresUserRepository(UserRepository):
    def __init__(self, database: Database):
        self._database = database

    @staticmethod
    def _normalized(username: str) -> str:
        return username.strip().lower()

    def _modules(self, session, user_id: uuid.UUID) -> List[str]:
        return list(session.execute(
            select(user_module_permissions.c.module_id)
            .where(user_module_permissions.c.user_id == user_id)
            .order_by(user_module_permissions.c.module_id)
        ).scalars())

    def get_by_username(self, username: str) -> Optional[User]:
        with self._database.get_session() as session:
            row = session.execute(select(users).where(
                users.c.normalized_username == self._normalized(username),
                users.c.deleted_at.is_(None),
            )).mappings().first()
            return _to_user(row, self._modules(session, row["id"])) if row else None

    def get_by_id(self, user_id: str) -> Optional[User]:
        uid = _as_uuid(user_id)
        with self._database.get_session() as session:
            row = session.execute(select(users).where(
                users.c.id == uid, users.c.deleted_at.is_(None)
            )).mappings().first()
            return _to_user(row, self._modules(session, uid)) if row else None

    def list_users(self) -> List[User]:
        with self._database.get_session() as session:
            rows = session.execute(select(users).where(
                users.c.deleted_at.is_(None)
            ).order_by(users.c.normalized_username)).mappings().all()
            return [_to_user(row, self._modules(session, row["id"])) for row in rows]

    def create(self, user: User) -> User:
        uid = _as_uuid(user.id)
        created_at = datetime.fromisoformat(user.created_at) if user.created_at else datetime.now(timezone.utc)
        try:
            with self._database.get_session() as session:
                session.execute(insert(users).values(
                    id=uid, username=user.username.strip(),
                    normalized_username=self._normalized(user.username),
                    password_hash=user.password_hash, role=user.role, active=user.active,
                    totp_secret_encrypted=_encrypt_totp(user.totp_secret),
                    totp_enabled=user.totp_enabled, created_at=created_at, updated_at=created_at,
                ))
                if user.allowed_modules:
                    session.execute(insert(user_module_permissions), [
                        {"user_id": uid, "module_id": module_id}
                        for module_id in user.effective_modules() if not user.is_admin
                    ])
        except IntegrityError as exc:
            raise ValueError(f"Username '{user.username}' already exists") from exc
        return user

    def update(self, user: User) -> User:
        uid = _as_uuid(user.id)
        try:
            with self._database.get_session() as session:
                result = session.execute(update(users).where(users.c.id == uid).values(
                    username=user.username.strip(), normalized_username=self._normalized(user.username),
                    password_hash=user.password_hash, role=user.role, active=user.active,
                    totp_secret_encrypted=_encrypt_totp(user.totp_secret),
                    totp_enabled=user.totp_enabled, updated_at=datetime.now(timezone.utc),
                ))
                if result.rowcount != 1:
                    raise ValueError(f"User id '{user.id}' not found")
                session.execute(delete(user_module_permissions).where(
                    user_module_permissions.c.user_id == uid
                ))
                modules = user.effective_modules() if not user.is_admin else []
                if modules:
                    session.execute(insert(user_module_permissions), [
                        {"user_id": uid, "module_id": module_id} for module_id in modules
                    ])
        except IntegrityError as exc:
            raise ValueError(f"Username '{user.username}' already exists") from exc
        return user

    def delete(self, user_id: str) -> bool:
        with self._database.get_session() as session:
            result = session.execute(update(users).where(
                users.c.id == _as_uuid(user_id), users.c.deleted_at.is_(None)
            ).values(active=False, deleted_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc)))
            return result.rowcount == 1

    def count(self) -> int:
        with self._database.get_session() as session:
            return int(session.execute(select(func.count()).select_from(users).where(
                users.c.deleted_at.is_(None)
            )).scalar_one())
