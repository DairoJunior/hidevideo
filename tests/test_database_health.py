import unittest
from types import SimpleNamespace

from backend.persistence.settings import DatabaseSettings


class _Connection:
    def __init__(self, revision="0001", error=None):
        self.revision = revision
        self.error = error

    def __enter__(self):
        if self.error:
            raise self.error
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement):
        sql = str(statement).lower()
        if "alembic_version" in sql:
            return SimpleNamespace(scalar_one_or_none=lambda: self.revision)
        return SimpleNamespace(scalar_one=lambda: 1)


class _Engine:
    def __init__(self, connection):
        self.connection = connection

    def connect(self):
        return self.connection


class DatabaseHealthTests(unittest.TestCase):
    def _database(self, connection):
        from backend.persistence.database import Database

        settings = DatabaseSettings(
            database_url="postgresql+psycopg://app:pw@db/app",
            migration_database_url="postgresql+psycopg://migrate:pw@db/app",
        )
        return Database(settings, engine=_Engine(connection), expected_revision="0001")

    def test_ready_when_database_and_revision_are_current(self):
        readiness = self._database(_Connection()).check_ready()

        self.assertTrue(readiness.ready)
        self.assertEqual(readiness.revision, "0001")

    def test_unreachable_database_returns_not_ready(self):
        readiness = self._database(_Connection(error=OSError("offline"))).check_ready()

        self.assertFalse(readiness.ready)
        self.assertEqual(readiness.reason, "database_unreachable")

    def test_revision_mismatch_returns_not_ready(self):
        readiness = self._database(_Connection(revision="old")).check_ready()

        self.assertFalse(readiness.ready)
        self.assertEqual(readiness.reason, "migration_required")

    def test_default_expected_revision_tracks_current_migration_head(self):
        from backend.persistence.database import Database

        settings = DatabaseSettings(
            database_url="postgresql+psycopg://app:pw@db/app",
            migration_database_url="postgresql+psycopg://migrate:pw@db/app",
        )
        readiness = Database(settings, engine=_Engine(_Connection("0006"))).check_ready()

        self.assertTrue(readiness.ready)


if __name__ == "__main__":
    unittest.main()
