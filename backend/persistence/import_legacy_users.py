"""Explicit, one-time import of the legacy users JSON file."""

from __future__ import annotations

import argparse
import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy import insert, select

from backend.auth.models import ALL_MODULES, VALID_ROLES, User
from backend.auth.postgres_user_repository import _encrypt_totp
from backend.persistence.database import Database, get_database
from backend.persistence.models import schema_imports, user_module_permissions, users

IMPORT_NAME = "legacy-users-json-v1"


@dataclass(frozen=True)
class ImportResult:
    already_imported: bool
    imported_rows: int
    backup_path: Optional[Path] = None


def _completed_import(database: Database) -> bool:
    with database.get_session() as session:
        completed = session.execute(select(schema_imports.c.name).where(
            schema_imports.c.name == IMPORT_NAME,
            schema_imports.c.completed_at.is_not(None),
        )).scalar_one_or_none()
    return completed is not None


def _validated_records(raw: bytes) -> list[User]:
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Legacy users file is not valid UTF-8 JSON") from exc
    if not isinstance(document, list):
        raise ValueError("Legacy users file must contain a JSON array")

    records = []
    seen = set()
    for index, item in enumerate(document):
        if not isinstance(item, dict):
            raise ValueError(f"Legacy user at index {index} must be an object")
        try:
            user = User.from_record(item)
            uuid.UUID(user.id)
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Invalid legacy user at index {index}") from exc
        normalized = user.username.strip().lower()
        if not normalized or normalized in seen or user.role not in VALID_ROLES:
            raise ValueError(f"Invalid or duplicate legacy user at index {index}")
        if any(module not in ALL_MODULES for module in user.allowed_modules):
            raise ValueError(f"Invalid module permission at index {index}")
        seen.add(normalized)
        records.append(user)
    return records


def import_legacy_users(database: Database, source) -> ImportResult:
    # Database guard deliberately precedes every source filesystem operation.
    if _completed_import(database):
        return ImportResult(True, 0)

    raw = source.read_bytes()
    records = _validated_records(raw)
    now = datetime.now(timezone.utc)
    checksum = hashlib.sha256(raw).hexdigest()

    with database.get_session() as session:
        for user in records:
            created = datetime.fromisoformat(user.created_at) if user.created_at else now
            session.execute(insert(users).values(
                id=uuid.UUID(user.id), username=user.username.strip(),
                normalized_username=user.username.strip().lower(), password_hash=user.password_hash,
                role=user.role, active=user.active,
                totp_secret_encrypted=_encrypt_totp(user.totp_secret),
                totp_enabled=user.totp_enabled, created_at=created, updated_at=now,
            ))
            permissions = user.allowed_modules if not user.is_admin else []
            if permissions:
                session.execute(insert(user_module_permissions), [
                    {"user_id": uuid.UUID(user.id), "module_id": module_id}
                    for module_id in permissions
                ])
        session.execute(insert(schema_imports).values(
            name=IMPORT_NAME, source_checksum=checksum, imported_rows=len(records),
            started_at=now, completed_at=now,
            result={"schema_version": 1, "status": "completed"},
        ))

    source_path = Path(source)
    backup = source_path.with_name("users.imported.backup.json")
    source_path.replace(backup)
    return ImportResult(False, len(records), backup)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    args = parser.parse_args()
    result = import_legacy_users(get_database(), args.source)
    if result.already_imported:
        print("Legacy users were already imported; source was not opened.")
    else:
        print(f"Imported {result.imported_rows} users; backup: {result.backup_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
