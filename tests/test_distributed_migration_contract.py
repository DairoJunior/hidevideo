import importlib
import unittest


class DistributedMigrationContractTests(unittest.TestCase):
    def test_revision_extends_resumable_upload_migration(self):
        migration = importlib.import_module(
            "backend.persistence.migrations.versions.0003_distributed_workers"
        )
        self.assertEqual(migration.revision, "0003")
        self.assertEqual(migration.down_revision, "0002")

    def test_catalog_tracks_shared_artifacts_and_retry_leases(self):
        models = importlib.import_module("backend.persistence.models")

        self.assertTrue({"object_key", "storage_backend"} <= set(models.uploads.c.keys()))
        self.assertTrue({"object_key", "storage_backend"} <= set(models.job_results.c.keys()))
        self.assertTrue(
            {"attempt_count", "max_attempts", "worker_id", "lease_expires_at"}
            <= set(models.jobs.c.keys())
        )

        constraint_names = {constraint.name for constraint in models.jobs.constraints}
        self.assertIn("ck_jobs_attempt_count", constraint_names)
        self.assertIn("ck_jobs_max_attempts", constraint_names)

    def test_claim_and_expired_lease_indexes_are_partial(self):
        models = importlib.import_module("backend.persistence.models")
        indexes = {index.name: index for index in models.jobs.indexes}

        self.assertIsNotNone(indexes["ix_jobs_claimable"].dialect_options["postgresql"]["where"])
        self.assertIsNotNone(indexes["ix_jobs_expired_lease"].dialect_options["postgresql"]["where"])
        self.assertEqual(models.jobs.schema, "hidevideo")
        self.assertEqual(models.uploads.schema, "hidevideo")
        self.assertEqual(models.job_results.schema, "hidevideo")


if __name__ == "__main__":
    unittest.main()
