import os
import unittest
from unittest.mock import patch


class DatabaseSettingsTests(unittest.TestCase):
    def test_runtime_database_url_is_required(self):
        from backend.persistence.settings import DatabaseSettings

        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "DATABASE_URL"):
                DatabaseSettings.from_env()

    def test_migration_url_is_kept_separate(self):
        from backend.persistence.settings import DatabaseSettings

        environment = {
            "DATABASE_URL": "postgresql+psycopg://app:pw@db/app",
            "MIGRATION_DATABASE_URL": "postgresql+psycopg://migrate:pw@db/app",
        }
        with patch.dict(os.environ, environment, clear=True):
            settings = DatabaseSettings.from_env()

        self.assertNotEqual(settings.database_url, settings.migration_database_url)
        self.assertEqual(settings.schema, "hidevideo")

    def test_local_compose_database_host_does_not_require_tls(self):
        from backend.persistence.settings import DatabaseSettings

        environment = {
            "DATABASE_URL": "postgresql+psycopg://app:pw@local-db:5432/app",
            "HIDEVIDEO_ENVIRONMENT": "local",
        }
        with patch.dict(os.environ, environment, clear=True):
            settings = DatabaseSettings.from_env()

        self.assertIn("@local-db:5432/", settings.database_url)

    def test_local_compose_hostname_is_not_trusted_outside_local_environment(self):
        from backend.persistence.settings import DatabaseSettings

        environment = {
            "DATABASE_URL": "postgresql+psycopg://app:pw@local-db:5432/app",
            "HIDEVIDEO_ENVIRONMENT": "production",
        }
        with patch.dict(os.environ, environment, clear=True):
            with self.assertRaisesRegex(RuntimeError, "verify-full"):
                DatabaseSettings.from_env()

    def test_remote_database_requires_verified_tls_and_ca(self):
        from backend.persistence.settings import DatabaseSettings

        with patch.dict(os.environ, {
            "DATABASE_URL": "postgresql+psycopg://app:pw@remote.example/app?sslmode=require",
        }, clear=True):
            with self.assertRaisesRegex(RuntimeError, "verify-full"):
                DatabaseSettings.from_env()

    def test_remote_database_accepts_verify_full(self):
        from backend.persistence.settings import DatabaseSettings

        with patch.dict(os.environ, {
            "DATABASE_URL": "postgresql+psycopg://app:pw@remote.example/app?sslmode=verify-full",
            "PGSSLROOTCERT": "/secure/ca.crt",
        }, clear=True):
            self.assertIn("verify-full", DatabaseSettings.from_env().database_url)


if __name__ == "__main__":
    unittest.main()
