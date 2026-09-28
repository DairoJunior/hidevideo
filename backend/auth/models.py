"""Domain models for authentication."""

from dataclasses import dataclass, asdict, field
from typing import List, Optional


# Supported roles
ROLE_ADMIN = "admin"
ROLE_USER = "user"
VALID_ROLES = {ROLE_ADMIN, ROLE_USER}

# HIDE VIDEO / HIDE IMAGE modules a regular user may be granted access to.
ALL_MODULES = [
    "hide_video_1", "hide_video_2", "hide_video_3", "hide_video_4",
    "hide_video_5", "hide_video_6", "hide_video_7",
    "hide_image_1", "hide_image_2",
    "media_tools",
]


@dataclass
class User:
    """A user account.

    ``password_hash`` stores the PBKDF2 derived key encoded together with its
    salt and iteration count (see ``security.hash_password``). It is never sent
    to clients.

    Two-factor auth (TOTP):
    - ``totp_secret``: base32 secret shared with the authenticator app. Secret,
      never sent to clients after initial enrollment.
    - ``totp_enabled``: True once the user has confirmed a valid code, which
      makes 2FA mandatory at login.
    """

    id: str
    username: str
    password_hash: str
    role: str = ROLE_USER
    created_at: str = ""
    active: bool = True
    totp_secret: Optional[str] = None
    totp_enabled: bool = False
    # HIDE VIDEO modules this user may access. Ignored for admins (who always
    # see everything). Empty by default: a new regular user gets no modules
    # until an admin explicitly grants them.
    allowed_modules: List[str] = field(default_factory=list)

    @property
    def is_admin(self) -> bool:
        return self.role == ROLE_ADMIN

    def effective_modules(self) -> List[str]:
        """Modules the user is actually allowed to use.

        Admins always get the full set; regular users get only what was
        explicitly granted.
        """
        if self.is_admin:
            return list(ALL_MODULES)
        granted = set(self.allowed_modules)
        return [m for m in ALL_MODULES if m in granted]

    def public_dict(self) -> dict:
        """Serialize without secrets (safe to send to clients)."""
        data = asdict(self)
        data.pop("password_hash", None)
        data.pop("totp_secret", None)
        # Expose only whether 2FA is on, never the secret.
        # Report the *effective* modules so the frontend can render correctly
        # (admins see all four even if their stored list is empty).
        data["allowed_modules"] = self.effective_modules()
        return data

    def to_record(self) -> dict:
        """Full serialization including the hash (for persistence)."""
        return asdict(self)

    @classmethod
    def from_record(cls, record: dict) -> "User":
        return cls(
            id=record["id"],
            username=record["username"],
            password_hash=record["password_hash"],
            role=record.get("role", ROLE_USER),
            created_at=record.get("created_at", ""),
            active=record.get("active", True),
            totp_secret=record.get("totp_secret"),
            totp_enabled=record.get("totp_enabled", False),
            allowed_modules=list(record.get("allowed_modules", [])),
        )
