import stat
import tempfile
import unittest
from pathlib import Path


class LocalBootstrapTests(unittest.TestCase):
    def test_generates_distinct_required_local_secrets(self):
        from scripts.bootstrap_local import build_local_environment

        environment = build_local_environment(None)
        self.assertGreaterEqual(len(environment["AUTH_SECRET_KEY"]), 43)
        self.assertNotEqual(environment["POSTGRES_PASSWORD"], environment["ADMIN_PASSWORD"])
        self.assertEqual(environment["HIDEVIDEO_ENVIRONMENT"], "local")
        self.assertEqual(environment["HIDEVIDEO_SELF_HOSTED_PROCESSING"], "1")
        self.assertEqual(environment["OBJECT_STORAGE_BACKEND"], "disk")
        self.assertFalse(any(name.startswith("LOCAL_S3_") for name in environment))

    def test_preserves_existing_secrets_on_second_run(self):
        from scripts.bootstrap_local import build_local_environment

        first = build_local_environment(None)
        self.assertEqual(build_local_environment(first), first)

    def test_written_file_is_owner_only_and_round_trips(self):
        from scripts.bootstrap_local import (
            build_local_environment,
            read_local_environment,
            write_local_environment,
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            destination = Path(temp_dir) / ".env.local"
            expected = build_local_environment(None)
            write_local_environment(destination, expected)
            self.assertEqual(stat.S_IMODE(destination.stat().st_mode), 0o600)
            self.assertEqual(read_local_environment(destination), expected)

    def test_existing_unknown_or_production_values_are_not_preserved(self):
        from scripts.bootstrap_local import build_local_environment

        environment = build_local_environment(
            {
                "DATABASE_URL": "postgresql://production.example/db",
                "R2_ENDPOINT_URL": "https://account.r2.cloudflarestorage.com",
                "UNRELATED_SECRET": "must-not-copy",
            }
        )
        self.assertNotIn("DATABASE_URL", environment)
        self.assertNotIn("R2_ENDPOINT_URL", environment)
        self.assertNotIn("UNRELATED_SECRET", environment)


if __name__ == "__main__":
    unittest.main()
