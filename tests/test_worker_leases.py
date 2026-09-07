import os
import unittest
from datetime import datetime, timezone
from unittest import mock

from sqlalchemy.dialects import postgresql


def _sql(statement):
    return str(statement.compile(
        dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
    )).lower()


class WorkerLeaseSqlTests(unittest.TestCase):
    def test_claim_locks_one_pending_job_without_waiting(self):
        from backend.workers.lease import claim_candidate_query

        sql = _sql(claim_candidate_query())
        self.assertIn("for update skip locked", sql)
        self.assertIn("state = 'pending'", sql)
        self.assertIn("limit 1", sql)
        self.assertIn("priority desc", sql)

    def test_renewal_requires_current_owner_and_unexpired_lease(self):
        from backend.workers.lease import renew_lease_statement

        sql = _sql(renew_lease_statement(
            "00000000-0000-0000-0000-000000000001",
            "gpu-a4500-01", datetime(2026, 8, 14, tzinfo=timezone.utc), 120,
        ))
        self.assertIn("worker_id = 'gpu-a4500-01'", sql)
        self.assertIn("state = 'processing'", sql)
        self.assertIn("lease_expires_at >", sql)

    def test_completion_requires_owner_and_live_lease(self):
        from backend.workers.lease import complete_owned_statement

        sql = _sql(complete_owned_statement(
            "00000000-0000-0000-0000-000000000001",
            "gpu-a4500-02", datetime(2026, 8, 14, tzinfo=timezone.utc),
        ))
        self.assertIn("worker_id = 'gpu-a4500-02'", sql)
        self.assertIn("lease_expires_at >", sql)
        self.assertIn("state='completed'", sql.replace(" ", ""))

    def test_progress_update_requires_current_owner_and_unexpired_lease(self):
        from backend.workers.lease import update_progress_statement

        sql = _sql(update_progress_statement(
            "00000000-0000-0000-0000-000000000001",
            "gpu-a4500-01", datetime(2026, 8, 14, tzinfo=timezone.utc),
            42.7, "Perturbing frames",
        ))
        # Same ownership guard as renew/complete: a fenced worker (lease lost
        # or job reassigned) can never write progress onto a job it no
        # longer owns.
        self.assertIn("worker_id = 'gpu-a4500-01'", sql)
        self.assertIn("state = 'processing'", sql)
        self.assertIn("lease_expires_at >", sql)
        self.assertIn("progress_percent=42", sql)
        self.assertIn("stage='perturbing frames'", sql)
        # Percent is clamped into [0, 100] before it ever reaches SQL.
        clamped = _sql(update_progress_statement(
            "00000000-0000-0000-0000-000000000001",
            "gpu-a4500-01", datetime(2026, 8, 14, tzinfo=timezone.utc),
            150, "Overshoot",
        ))
        self.assertIn("progress_percent=100", clamped)

    def test_expired_jobs_retry_until_ceiling_then_fail(self):
        from backend.workers.lease import requeue_expired_statement

        sql = _sql(requeue_expired_statement(datetime(2026, 8, 14, tzinfo=timezone.utc)))
        self.assertIn("attempt_count + 1 >=", sql)
        self.assertIn("then 'failed'", sql)
        self.assertIn("else 'pending'", sql)
        self.assertIn("worker_id=null", sql.replace(" ", ""))


if __name__ == "__main__":
    unittest.main()


class InProcessWorkerIdTests(unittest.TestCase):
    """Issue "c" from the original risk list, the in-process half.

    ``save()`` used to stamp ``worker_id = "gpu-primary"`` on every job it moved
    to ``processing``. The distributed half closed in ``8e892e9`` — those
    workers go through the lease statements and write their real claimed id —
    but the CLI and the desktop bundle still reach ``save()``, and naming a GPU
    worker that is not running the job is not a neutral placeholder: the admin
    queue view reads this column, so a desktop run showed the GPU box as busy.
    """

    def test_default_is_honest_about_running_in_process(self):
        from backend.storage.job_repository import (
            DEFAULT_INPROCESS_WORKER_ID,
            PostgresJobRepository,
        )

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HIDEVIDEO_WORKER_ID", None)
            repository = PostgresJobRepository(database=None)

        self.assertEqual(repository.worker_id, DEFAULT_INPROCESS_WORKER_ID)
        self.assertNotEqual(repository.worker_id, "gpu-primary")

    def test_the_environment_overrides_it(self):
        """The same variable the Runpod handlers honour, so one convention covers
        every worker that can write this column."""
        from backend.storage.job_repository import PostgresJobRepository

        with mock.patch.dict(os.environ, {"HIDEVIDEO_WORKER_ID": "desktop-mateus"}):
            self.assertEqual(
                PostgresJobRepository(database=None).worker_id, "desktop-mateus"
            )

    def test_an_explicit_argument_wins_over_the_environment(self):
        from backend.storage.job_repository import PostgresJobRepository

        with mock.patch.dict(os.environ, {"HIDEVIDEO_WORKER_ID": "from-env"}):
            self.assertEqual(
                PostgresJobRepository(database=None, worker_id="explicit").worker_id,
                "explicit",
            )
