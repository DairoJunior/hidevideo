import unittest
import uuid
from datetime import datetime, timedelta, timezone


class _Sessions:
    def __init__(self, row):
        self.row = row

    def get_session(self, session_id, user_id=None):
        if self.row and str(self.row["id"]) == session_id and str(self.row["user_id"]) == user_id:
            return self.row
        return None


class DesktopSessionEnforcementTests(unittest.TestCase):
    def test_revoked_desktop_session_rejects_unexpired_access_token(self):
        from backend.auth.dependencies import require_active_desktop_session

        session_id = str(uuid.uuid4())
        user_id = str(uuid.uuid4())
        row = {
            "id": uuid.UUID(session_id),
            "user_id": uuid.UUID(user_id),
            "state": "revoked",
            "revoked_at": datetime.now(timezone.utc),
            "expires_at": datetime.now(timezone.utc) + timedelta(days=1),
        }
        with self.assertRaisesRegex(ValueError, "desktop_session_inactive"):
            require_active_desktop_session(
                {"client_type": "desktop", "desktop_session_id": session_id},
                user_id,
                repository=_Sessions(row),
            )

    def test_active_matching_desktop_session_is_accepted(self):
        from backend.auth.dependencies import require_active_desktop_session

        session_id = str(uuid.uuid4())
        user_id = str(uuid.uuid4())
        row = {
            "id": uuid.UUID(session_id),
            "user_id": uuid.UUID(user_id),
            "state": "active",
            "revoked_at": None,
            "expires_at": datetime.now(timezone.utc) + timedelta(days=1),
        }
        self.assertIsNone(require_active_desktop_session(
            {"client_type": "desktop", "desktop_session_id": session_id},
            user_id,
            repository=_Sessions(row),
        ))


if __name__ == "__main__":
    unittest.main()
