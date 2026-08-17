from pathlib import Path

from backend.models.worker_readiness import WorkerReadiness, warm_verified_artifacts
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


def test_warmup_loads_every_artifact_once_and_reuses_release_marker(tmp_path):
    class Artifact:
        def __init__(self, name):
            self.id = name
            self.destination = f"models/{name}.pt"
    class Manifest:
        release = "v1"
        artifacts = (Artifact("one"), Artifact("two"))
    for artifact in Manifest.artifacts:
        path = tmp_path / artifact.destination
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"model")
    loaded = []
    warm_verified_artifacts(Manifest, tmp_path, loader=lambda path, key: loaded.append((path, key)))
    warm_verified_artifacts(Manifest, tmp_path, loader=lambda *_: (_ for _ in ()).throw(AssertionError("marker must skip")))
    assert [key for _, key in loaded] == ["one", "two"]
