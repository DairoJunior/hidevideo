import pytest

from backend.api.routes_process import normalize_process_idempotency_key
from backend.core.job_manager import Job, JobManager, JobStatus


def test_process_idempotency_key_is_narrow_and_optional():
    assert normalize_process_idempotency_key(None) is None
    assert normalize_process_idempotency_key("batch-1:item_2") == "batch-1:item_2"
    for value in ("short", "spaces are unsafe", "x" * 129):
        with pytest.raises(ValueError, match="invalid_process_idempotency_key"):
            normalize_process_idempotency_key(value)


def test_job_manager_returns_repository_winner_for_idempotent_retry():
    existing = Job(
        job_id="existing-job", video_id="upload-1", owner_id="owner-1",
        status=JobStatus.PROCESSING,
        config={"_client_request_id": "batch-1:item-1"},
    )

    class Repository:
        def create(self, _candidate):
            return existing

    manager = JobManager(Repository())
    result = manager.create_job(
        "upload-1", {"_client_request_id": "batch-1:item-1"}, owner_id="owner-1",
    )

    assert result is existing
    assert result.idempotency_reused is True
