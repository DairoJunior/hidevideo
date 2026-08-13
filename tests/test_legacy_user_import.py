import json
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path


class _ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _GuardSession:
    def __init__(self, completed):
        self.completed = completed

    def execute(self, *_args, **_kwargs):
        return _ScalarResult(self.completed)


class _Database:
    def __init__(self, completed):
        self.completed = completed

    @contextmanager
    def get_session(self):
        yield _GuardSession(self.completed)


class _UnreadablePath:
    def read_bytes(self):
        raise AssertionError("legacy JSON must not be opened")


class LegacyUserImportTests(unittest.TestCase):
    def test_completed_import_is_checked_before_source_is_opened(self):
        from backend.persistence.import_legacy_users import import_legacy_users

        result = import_legacy_users(_Database(completed="legacy-users-json-v1"), _UnreadablePath())

        self.assertTrue(result.already_imported)
        self.assertEqual(result.imported_rows, 0)

    def test_malformed_legacy_document_is_rejected(self):
        from backend.persistence.import_legacy_users import import_legacy_users

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "users.json"
            source.write_text(json.dumps({"users": []}), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "JSON array"):
                import_legacy_users(_Database(completed=None), source)

            self.assertTrue(source.exists())


if __name__ == "__main__":
    unittest.main()
