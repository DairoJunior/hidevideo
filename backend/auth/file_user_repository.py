"""JSON-file backed user repository.

Stores users in a single JSON file. Suitable for local / single-process use.
Access is guarded by a lock so concurrent requests inside one process do not
corrupt the file. For multi-process or production use, swap this out for
``PostgresUserRepository`` — the interface is identical.
"""

import json
import logging
import os
import threading
from pathlib import Path
from typing import List, Optional

from backend.auth.models import User
from backend.auth.user_repository import UserRepository

logger = logging.getLogger(__name__)


class FileUserRepository(UserRepository):
    def __init__(self, path: Path):
        self._path = Path(path)
        self._lock = threading.RLock()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        if not self._path.exists():
            self._write_all([])

    # --- internal helpers -------------------------------------------------
    def _read_all(self) -> List[dict]:
        with self._lock:
            try:
                with open(self._path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
            except (FileNotFoundError, json.JSONDecodeError):
                return []
            if not isinstance(data, list):
                return []
            return data

    def _write_all(self, records: List[dict]) -> None:
        with self._lock:
            tmp = self._path.with_suffix(".tmp")
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(records, fh, indent=2, ensure_ascii=False)
            os.replace(tmp, self._path)

    # --- interface --------------------------------------------------------
    def get_by_username(self, username: str) -> Optional[User]:
        uname = username.strip().lower()
        for rec in self._read_all():
            if rec.get("username", "").lower() == uname:
                return User.from_record(rec)
        return None

    def get_by_id(self, user_id: str) -> Optional[User]:
        for rec in self._read_all():
            if rec.get("id") == user_id:
                return User.from_record(rec)
        return None

    def list_users(self) -> List[User]:
        return [User.from_record(rec) for rec in self._read_all()]

    def create(self, user: User) -> User:
        with self._lock:
            records = self._read_all()
            for rec in records:
                if rec.get("username", "").lower() == user.username.lower():
                    raise ValueError(f"Username '{user.username}' already exists")
            records.append(user.to_record())
            self._write_all(records)
        logger.info("Created user %s (role=%s)", user.username, user.role)
        return user

    def update(self, user: User) -> User:
        with self._lock:
            records = self._read_all()
            found = False
            for i, rec in enumerate(records):
                if rec.get("id") == user.id:
                    records[i] = user.to_record()
                    found = True
                    break
            if not found:
                raise ValueError(f"User id '{user.id}' not found")
            self._write_all(records)
        return user

    def delete(self, user_id: str) -> bool:
        with self._lock:
            records = self._read_all()
            new_records = [r for r in records if r.get("id") != user_id]
            if len(new_records) == len(records):
                return False
            self._write_all(new_records)
        return True

    def count(self) -> int:
        return len(self._read_all())
