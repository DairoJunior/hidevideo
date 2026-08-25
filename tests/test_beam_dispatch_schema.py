"""Migration 0010: the dispatch columns and the ``queued`` job state.

The state is the risky part. ``PostgresJobRepository._load`` builds a
``JobStatus`` from whatever the row says, so a value the enum does not know
raises rather than degrading, and several places decide whether a job is still
"active" by listing states by hand. These tests pin the pieces that have to
agree, in both directions.
"""

import ast
import importlib
import pathlib
import unittest

_BEAM_APP = pathlib.Path(__file__).resolve().parents[1] / "engine" / "beam_app.py"


def _pool_modules_from_source():
    """Return ``engine/beam_app.py``'s POOL_MODULES without importing it."""
    tree = ast.parse(_BEAM_APP.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "POOL_MODULES"
            for target in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError("POOL_MODULES is no longer defined in engine/beam_app.py")


class DispatchMigrationTests(unittest.TestCase):
    def setUp(self):
        self.migration = importlib.import_module(
            "backend.persistence.migrations.versions.0010_beam_dispatch"
        )
        self.models = importlib.import_module("backend.persistence.models")

    def test_migration_follows_the_model_registry_revision(self):
        # Renumbered when main's 0009 (HV5's blocked state) landed first:
        # two migrations claiming 0009 would give Alembic two heads.
        self.assertEqual(self.migration.revision, "0010")
        self.assertEqual(self.migration.down_revision, "0009")

    def test_runtime_metadata_carries_the_dispatch_columns(self):
        columns = self.models.jobs.c

        self.assertIn("external_task_id", columns)
        self.assertIn("dispatched_at", columns)
        self.assertIn("pool", columns)

    def test_pool_stays_nullable_while_the_python_enqueue_path_lives(self):
        """``job_repository.create`` does not set a pool, so a NOT NULL column
        would break every job the FastAPI app still creates."""
        self.assertTrue(self.models.jobs.c.pool.nullable)

    def test_pool_values_are_constrained(self):
        constraints = {c.name for c in self.models.jobs.constraints}

        self.assertIn("ck_jobs_pool", constraints)

    def test_the_watchdog_index_is_partial(self):
        """The reconciler only ever sweeps non-terminal rows; indexing the whole
        table would be a cost with nothing to show for it."""
        index = {index.name: index for index in self.models.jobs.indexes}[
            "ix_jobs_dispatch_watchdog"
        ]

        self.assertIsNotNone(index.dialect_options["postgresql"]["where"])

    def test_the_pool_map_matches_the_worker_routing_table(self):
        """The migration deliberately duplicates ``POOL_MODULES`` rather than
        importing it — a migration has to keep emitting the same SQL forever.
        Duplication is only safe while something notices it drifting.

        Read out of the source with ``ast`` rather than imported: ``beam_app``
        needs the optional ``beam-client``, which CI does not install, and a
        drift check that silently skips is not a check.
        """
        self.assertEqual(
            {pool: tuple(modules) for pool, modules in self.migration.POOL_BY_MODULE.items()},
            {pool: tuple(modules) for pool, modules in _pool_modules_from_source().items()},
        )


class QueuedStateTests(unittest.TestCase):
    def test_the_enum_knows_the_state_the_database_now_allows(self):
        from engine.jobs import JobStatus

        self.assertEqual(JobStatus.QUEUED.value, "queued")
        self.assertEqual(JobStatus("queued"), JobStatus.QUEUED)

    def test_the_state_constraint_and_the_enum_agree(self):
        """A state the database accepts but the enum does not would raise the
        moment that row was read back."""
        from engine.jobs import JobStatus

        models = importlib.import_module("backend.persistence.models")
        constraint = next(
            c for c in models.jobs.constraints if c.name == "ck_jobs_state"
        )
        allowed = {
            token.strip().strip("'")
            for token in str(constraint.sqltext).split("(", 1)[1].rstrip(")").split(",")
        }

        self.assertEqual(allowed, {status.value for status in JobStatus})

    def test_a_queued_job_still_owns_its_resources(self):
        """Quotas, the duplicate-job check and the upload-delete guard all read
        this one tuple; a queued job is with the task queue and will run."""
        from backend.storage.job_repository import ACTIVE_JOB_STATES

        self.assertEqual(ACTIVE_JOB_STATES, ("pending", "queued", "processing"))

    def test_the_upload_delete_guard_uses_the_same_set(self):
        import backend.api.routes_upload as routes_upload
        from backend.storage.job_repository import ACTIVE_JOB_STATES

        self.assertIs(routes_upload.ACTIVE_JOB_STATES, ACTIVE_JOB_STATES)


class RevisionGateTests(unittest.TestCase):
    def test_the_application_expects_the_new_revision(self):
        database = importlib.import_module("backend.persistence.database")
        import inspect

        signature = inspect.signature(database.Database.__init__)

        self.assertEqual(signature.parameters["expected_revision"].default, "0010")


if __name__ == "__main__":
    unittest.main()
