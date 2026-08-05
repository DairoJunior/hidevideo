"""Abstract user repository.

This defines the storage-agnostic interface used by the auth layer. A local
JSON-file implementation is provided in ``file_user_repository.py``; a
PostgreSQL implementation can be dropped in later (see
``postgres_user_repository.py``) without changing any calling code.
"""

from abc import ABC, abstractmethod
from typing import List, Optional

from backend.auth.models import User


class UserRepository(ABC):
    """Storage interface for user accounts."""

    @abstractmethod
    def get_by_username(self, username: str) -> Optional[User]:
        """Return the user with this username, or None."""

    @abstractmethod
    def get_by_id(self, user_id: str) -> Optional[User]:
        """Return the user with this id, or None."""

    @abstractmethod
    def list_users(self) -> List[User]:
        """Return all users."""

    @abstractmethod
    def create(self, user: User) -> User:
        """Persist a new user. Raises ValueError if username already exists."""

    @abstractmethod
    def update(self, user: User) -> User:
        """Persist changes to an existing user."""

    @abstractmethod
    def delete(self, user_id: str) -> bool:
        """Remove a user. Returns True if a user was removed."""

    @abstractmethod
    def count(self) -> int:
        """Return the number of users (used to seed the first admin)."""
