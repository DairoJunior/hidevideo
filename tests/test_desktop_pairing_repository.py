import importlib
import unittest
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from sqlalchemy.dialects import postgresql


class _Mappings:
    def __init__(self, row):
        self.row = row

    def first(self):
        return self.row


class _Result:
    def __init__(self, row=None):
        self.row = row

    def mappings(self):
        return _Mappings(self.row)


class _Session:
    def __init__(self, results):
        self.results = list(results)
        self.statements = []

    def execute(self, statement):
        self.statements.append(statement)
        return self.results.pop(0)


class _Database:
    def __init__(self, results):
        self.session = _Session(results)

    @contextmanager
    def get_session(self):
        yield self.session


class DesktopPairingRepositoryTests(unittest.TestCase):
    def test_revision_adds_private_pairing_tables(self):
        models = importlib.import_module("backend.persistence.models")
        migration = importlib.import_module(
            "backend.persistence.migrations.versions.0005_desktop_pairing"
        )

        self.assertEqual(migration.revision, "0005")
        self.assertEqual(migration.down_revision, "0004")
        self.assertEqual(models.desktop_authorizations.schema, "hidevideo")
        self.assertEqual(models.desktop_sessions.schema, "hidevideo")
        self.assertNotIn("authorization_code", models.desktop_authorizations.c.keys())
        self.assertNotIn("refresh_token", models.desktop_sessions.c.keys())
        self.assertIn("code_hash", models.desktop_authorizations.c.keys())
        self.assertIn("refresh_token_hash", models.desktop_sessions.c.keys())
        self.assertIn("refresh_count", models.desktop_sessions.c.keys())

    def test_authorization_consumption_is_atomic_expiring_and_single_use(self):
        from backend.auth.desktop_session_repository import DesktopSessionRepository

        row = {"id": uuid.uuid4(), "user_id": uuid.uuid4(), "state": "consumed"}
        database = _Database([_Result(row)])
        result = DesktopSessionRepository(database).consume_authorization(
            "a" * 64, datetime.now(timezone.utc)
        )

        self.assertEqual(result["state"], "consumed")
        sql = str(database.session.statements[0].compile(dialect=postgresql.dialect()))
        self.assertIn("desktop_authorizations.code_hash", sql)
        self.assertIn("desktop_authorizations.consumed_at IS NULL", sql)
        self.assertIn("desktop_authorizations.expires_at >", sql)
        self.assertIn("desktop_authorizations.state", sql)
        self.assertIn("RETURNING", sql)

    def test_refresh_rotation_requires_current_hash_and_active_family(self):
        from backend.auth.desktop_session_repository import DesktopSessionRepository

        session_id = str(uuid.uuid4())
        database = _Database([_Result(None)])
        result = DesktopSessionRepository(database).rotate_refresh(
            session_id=session_id,
            current_hash="b" * 64,
            replacement_hash="c" * 64,
            expires_at=datetime.now(timezone.utc) + timedelta(days=30),
            now=datetime.now(timezone.utc),
        )

        self.assertIsNone(result)
        sql = str(database.session.statements[0].compile(dialect=postgresql.dialect()))
        self.assertIn("desktop_sessions.refresh_token_hash", sql)
        self.assertIn("desktop_sessions.revoked_at IS NULL", sql)
        self.assertIn("desktop_sessions.expires_at >", sql)
        self.assertIn("desktop_sessions.refresh_count <", sql)
        self.assertIn("RETURNING", sql)

    def test_reuse_revokes_family_without_storing_raw_refresh_value(self):
        from backend.auth.desktop_session_repository import DesktopSessionRepository

        database = _Database([_Result({"id": uuid.uuid4(), "state": "revoked"})])
        result = DesktopSessionRepository(database).revoke_refresh_family(
            family_id=str(uuid.uuid4()), reason="refresh_reuse"
        )

        self.assertEqual(result["state"], "revoked")
        sql = str(database.session.statements[0].compile(dialect=postgresql.dialect()))
        self.assertIn("desktop_sessions.family_id", sql)
        self.assertIn("desktop_sessions.revoked_at IS NULL", sql)


if __name__ == "__main__":
    unittest.main()
