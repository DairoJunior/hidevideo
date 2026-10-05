import importlib
import os
import subprocess
import sys
import unittest


class MigrationContractTests(unittest.TestCase):
    def test_baseline_uses_private_schema_and_expected_tables(self):
        models = importlib.import_module("backend.persistence.models")
        migration = importlib.import_module(
            "backend.persistence.migrations.versions.0001_persistence_baseline"
        )

        self.assertEqual(migration.revision, "0001")
        self.assertIsNone(migration.down_revision)
        self.assertEqual(models.SCHEMA, "hidevideo")
        self.assertEqual(
            set(models.metadata.tables),
            {
                "hidevideo.users",
                "hidevideo.user_module_permissions",
                "hidevideo.sessions",
                "hidevideo.desktop_authorizations",
                "hidevideo.desktop_sessions",
                "hidevideo.login_attempts",
                "hidevideo.uploads",
                "hidevideo.jobs",
                "hidevideo.job_events",
                "hidevideo.job_results",
                "hidevideo.job_artifacts",
                "hidevideo.schema_imports",
                "hidevideo.billing_plans",
                "hidevideo.subscriptions",
                "hidevideo.billing_events",
                "hidevideo.usage_periods",
                "hidevideo.usage_ledger",
                "hidevideo.billing_overrides",
                "hidevideo.billing_checkout_links",
                "hidevideo.model_releases",
                "hidevideo.model_artifacts",
                "hidevideo.worker_model_inventory",
                "hidevideo.model_update_events",
            },
        )

    def test_json_payloads_require_a_schema_version(self):
        models = importlib.import_module("backend.persistence.models")

        constraint_names = {
            constraint.name
            for table in (models.jobs, models.job_results)
            for constraint in table.constraints
        }
        self.assertIn("ck_jobs_config_schema_version", constraint_names)
        self.assertIn("ck_job_results_payload_schema_version", constraint_names)

    def test_queue_and_retention_indexes_are_partial(self):
        models = importlib.import_module("backend.persistence.models")

        indexes = {
            index.name: index
            for table in models.metadata.tables.values()
            for index in table.indexes
        }
        self.assertIsNotNone(indexes["ix_jobs_claimable"].dialect_options["postgresql"]["where"])
        self.assertIsNotNone(indexes["ix_uploads_expiring"].dialect_options["postgresql"]["where"])

    def test_baseline_renders_as_offline_postgresql_sql(self):
        environment = os.environ.copy()
        environment.update(
            DATABASE_URL="postgresql+psycopg://app:pw@localhost/app",
            MIGRATION_DATABASE_URL="postgresql+psycopg://migrate:pw@localhost/app",
        )
        result = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
            cwd=os.getcwd(),
            env=environment,
            capture_output=True,
            text=True,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('create schema if not exists "hidevideo"', result.stdout.lower())
        baseline_sql = result.stdout.split("-- Running upgrade 0001 -> 0002", 1)[0]
        self.assertNotIn("expected_size", baseline_sql)
        self.assertNotIn("desktop_sessions", baseline_sql)
        self.assertIn(
            "expected_size between 0 and 314572800 or upload_completed_at is not null",
            result.stdout.lower(),
        )


if __name__ == "__main__":
    unittest.main()
