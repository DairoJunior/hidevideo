import ast
import pathlib
import unittest
from types import SimpleNamespace

from backend.persistence.settings import DatabaseSettings

_VERSIONS = (
    pathlib.Path(__file__).resolve().parents[1]
    / "backend" / "persistence" / "migrations" / "versions"
)


def _migration_head():
    """Return the revision nothing else supersedes.

    Derived from the migration files rather than written down here, so this
    test keeps testing what its name says instead of becoming a literal that
    has to be bumped by hand on every migration — which is the same chore the
    revision gate exists to catch.
    """
    revisions, superseded = set(), set()
    for path in _VERSIONS.glob("[0-9]*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if not isinstance(node, ast.Assign):
                continue
            for target in node.targets:
                if not isinstance(target, ast.Name):
                    continue
                value = ast.literal_eval(node.value)
                if target.id == "revision":
                    revisions.add(value)
                elif target.id == "down_revision" and value is not None:
                    superseded.add(value)

    heads = revisions - superseded
    assert len(heads) == 1, f"expected exactly one migration head, found {sorted(heads)}"
    return heads.pop()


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

    def test_a_schema_ahead_of_this_build_is_still_served(self):
        # Exact equality made every schema move an outage in both directions and
        # made rollback across a migration impossible. Migrating first now leaves
        # the running processes serving.
        readiness = self._database(_Connection(revision="0002")).check_ready()

        self.assertTrue(
            readiness.ready,
            "a schema ahead of this build should serve; expand/contract "
            "migrations depend on it",
        )

    def test_a_schema_behind_this_build_is_withheld(self):
        database = self._database(_Connection(revision="0001"))
        database.expected_revision = "0002"

        readiness = database.check_ready()

        self.assertFalse(readiness.ready)
        self.assertEqual(readiness.reason, "migration_required")

    def test_an_unorderable_revision_falls_back_to_exact_equality(self):
        # A revision this cannot order is one it must not guess about, so the
        # old rule applies and the mismatch is withheld.
        from backend.persistence.database import _revision_at_least

        self.assertTrue(_revision_at_least("abc123", "abc123"))
        self.assertFalse(_revision_at_least("abc123", "0011"))
        self.assertFalse(_revision_at_least(None, "0011"))
        # The case a lexicographic comparison gets wrong.
        self.assertTrue(_revision_at_least("100", "99"))

    def test_default_expected_revision_tracks_current_migration_head(self):
        from backend.persistence.database import Database

        settings = DatabaseSettings(
            database_url="postgresql+psycopg://app:pw@db/app",
            migration_database_url="postgresql+psycopg://migrate:pw@db/app",
        )
        head = _migration_head()
        readiness = Database(
            settings, engine=_Engine(_Connection(head))
        ).check_ready()

        self.assertTrue(
            readiness.ready,
            f"the app expects a revision other than the migration head {head!r}; "
            "a deploy would come up in maintenance mode",
        )


if __name__ == "__main__":
    unittest.main()
