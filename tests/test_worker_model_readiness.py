from pathlib import Path

from backend.models.worker_readiness import WorkerReadiness
from backend.workers.runner import WorkerRunner


class Jobs:
    def __init__(self):
        self.claim_calls = 0
    def claim_next(self, *_):
        self.claim_calls += 1


def test_worker_never_claims_before_models_are_ready(tmp_path):
    jobs = Jobs()
    runner = WorkerRunner(
        worker_id="worker", job_repository=jobs, upload_repository=object(),
        object_store=object(), pipeline=lambda *_: None, workspace_root=tmp_path,
        readiness=WorkerReadiness("blocked", errors=("missing",)),
    )
    assert runner.run_once() is False
    assert jobs.claim_calls == 0


def test_ready_worker_may_claim(tmp_path):
    jobs = Jobs()
    runner = WorkerRunner(
        worker_id="worker", job_repository=jobs, upload_repository=object(),
        object_store=object(), pipeline=lambda *_: None, workspace_root=tmp_path,
        readiness=WorkerReadiness("ready"),
    )
    assert runner.run_once() is False
    assert jobs.claim_calls == 1
