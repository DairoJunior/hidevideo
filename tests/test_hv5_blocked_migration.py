import importlib
import unittest
from unittest.mock import patch


class HV5BlockedMigrationTests(unittest.TestCase):
    def test_migration_replaces_job_state_constraint_with_blocked(self):
        migration = importlib.import_module(
            "backend.persistence.migrations.versions.0009_hv5_blocked_job_state"
        )

        with patch.object(migration.op, "drop_constraint") as drop, patch.object(
            migration.op, "create_check_constraint"
        ) as create:
            migration.upgrade()

        drop.assert_called_once_with(
            "ck_jobs_state", "jobs", schema="hidevideo", type_="check"
        )
        expression = create.call_args.args[2]
        self.assertIn("'blocked'", expression)


if __name__ == "__main__":
    unittest.main()
