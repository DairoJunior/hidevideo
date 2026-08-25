"""Migration 0011: the media_tasks table.

The table is written and read only by the Go control plane, so nothing in this
repository exercises it at runtime. What these tests pin is the part two
languages have to agree on anyway: the revision the application gates on, the
states and kinds the Go store writes, and the two invariants the database
enforces on its behalf — exactly one subject, and one open task per request.
"""

import importlib
import inspect
import pathlib
import re
import unittest

_GO_STORE = pathlib.Path(__file__).resolve().parents[1] / "go" / "internal" / "mediatasks" / "mediatasks.go"


class MediaTasksMigrationTests(unittest.TestCase):
    def setUp(self):
        self.migration = importlib.import_module(
            "backend.persistence.migrations.versions.0011_media_tasks"
        )
        self.models = importlib.import_module("backend.persistence.models")

    def test_migration_follows_the_dispatch_revision(self):
        self.assertEqual(self.migration.revision, "0011")
        self.assertEqual(self.migration.down_revision, "0010")

    def test_runtime_metadata_carries_the_table(self):
        self.assertIn("hidevideo.media_tasks", self.models.metadata.tables)

    def test_states_have_no_processing(self):
        # A media-task worker reports a verdict once and never reports
        # progress, so a 'processing' state would be one nothing ever writes
        # and everything reading the table would still have to handle.
        self.assertEqual(self.migration.TASK_STATES, ("pending", "queued", "completed", "failed"))

    def test_kinds_are_the_three_surfaces_that_stayed_on_fastapi(self):
        self.assertEqual(self.migration.TASK_KINDS, ("compress", "rescale", "reference_face"))

    def test_exactly_one_subject_is_enforced_by_the_database(self):
        # A task with neither subject has nothing to read; one with both is
        # ambiguous. Go relies on this rather than checking it twice.
        constraints = {
            constraint.name: getattr(constraint, "sqltext", None)
            for constraint in self.models.media_tasks.constraints
        }
        self.assertIn("ck_media_tasks_one_subject", constraints)
        self.assertIn("<>", str(constraints["ck_media_tasks_one_subject"]))

    def test_the_dedupe_index_excludes_failed_tasks(self):
        # A failed task must not block a retry of the same request; a completed
        # one must still be found, so the repeat ask is answered without
        # paying for a second container.
        index = next(
            index for index in self.models.media_tasks.indexes
            if index.name == "uq_media_tasks_dedupe"
        )
        self.assertTrue(index.unique)
        self.assertIn("state <> 'failed'", str(index.dialect_options["postgresql"]["where"]))


class GoStoreAgreesWithTheSchemaTests(unittest.TestCase):
    """The Go store is the only writer; its vocabulary has to be the table's."""

    def setUp(self):
        if not _GO_STORE.exists():
            self.skipTest("the Go media-task store is not present in this checkout")
        self.source = _GO_STORE.read_text(encoding="utf-8")
        self.migration = importlib.import_module(
            "backend.persistence.migrations.versions.0011_media_tasks"
        )

    def _go_consts(self, prefix):
        return set(re.findall(prefix + r'\w+\s+=\s+"([a-z_]+)"', self.source))

    def test_go_writes_only_states_the_constraint_admits(self):
        self.assertEqual(self._go_consts("State"), set(self.migration.TASK_STATES))

    def test_go_writes_only_kinds_the_constraint_admits(self):
        self.assertEqual(self._go_consts("Kind"), set(self.migration.TASK_KINDS))


class RevisionGateTests(unittest.TestCase):
    """Moved here from 0010's tests: the gate tracks the head, not a migration."""

    def test_the_application_expects_the_new_revision(self):
        database = importlib.import_module("backend.persistence.database")

        signature = inspect.signature(database.Database.__init__)

        self.assertEqual(signature.parameters["expected_revision"].default, "0011")

    def test_the_go_control_plane_expects_the_same_revision(self):
        # Both stacks fail closed on a revision they do not agree with, so a
        # bump that moves only one of them takes that one out of service.
        config = (
            pathlib.Path(__file__).resolve().parents[1] / "go" / "internal" / "config" / "config.go"
        ).read_text(encoding="utf-8")

        self.assertIn('const ExpectedRevision = "0011"', config)


if __name__ == "__main__":
    unittest.main()
