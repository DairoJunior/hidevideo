from __future__ import annotations

import asyncio
import uuid
from unittest.mock import Mock, patch

import pytest

from backend.api import routes_process
from backend.auth.models import User
from backend.core.job_manager import Job


def test_cloud_dispatch_routes_hv2_with_file_size() -> None:
    submitted = Mock(submitted=True, request_id="runpod-1", error_code=None)

    with patch.object(routes_process, "RunPodDispatcher") as dispatcher_cls:
        dispatcher_cls.return_value.submit.return_value = submitted
        result = routes_process.dispatch_cloud_job(
            "00000000-0000-0000-0000-000000000001",
            "hide_video_2",
            attempt_id="00000000-0000-0000-0000-000000000099",
            file_size_bytes=1234,
        )

    assert result is submitted
    dispatcher_cls.return_value.submit.assert_called_once_with(
        "00000000-0000-0000-0000-000000000001",
        "gpu-video",
        attempt_id="00000000-0000-0000-0000-000000000099",
        file_size_bytes=1234,
    )


def test_cloud_dispatch_failure_is_fail_closed() -> None:
    failed = Mock(submitted=False, request_id=None, error_code="request_failed")

    with patch.object(routes_process, "RunPodDispatcher") as dispatcher_cls:
        dispatcher_cls.return_value.submit.return_value = failed
        with pytest.raises(RuntimeError, match="runpod_dispatch_request_failed"):
            routes_process.dispatch_cloud_job(
                "job-1", "hide_video_7", attempt_id="attempt-1",
            )


def test_cloud_route_persists_attempt_before_dispatch_and_provider_id_after(monkeypatch):
    order = []
    job = Job(
        job_id="00000000-0000-0000-0000-000000000001",
        video_id="00000000-0000-0000-0000-000000000002",
        owner_id="00000000-0000-0000-0000-000000000003",
        config={"hide_mode": "hide_video_1"},
    )
    user = User(id=job.owner_id, username="admin", password_hash="x", role="admin")
    repository = Mock()
    repository.prepare_runpod_attempt.side_effect = lambda job_id, attempt_id: (
        order.append(("prepare", job_id, attempt_id)) or True
    )
    repository.record_runpod_request.side_effect = lambda job_id, attempt_id, request_id: (
        order.append(("record", job_id, attempt_id, request_id)) or True
    )
    monkeypatch.setattr(routes_process, "USE_DISTRIBUTED_WORKERS", True)
    monkeypatch.setattr(routes_process, "is_desktop_runtime", lambda: False)
    monkeypatch.setattr(routes_process.file_store, "get_file", lambda _video_id: {
        "path": "/missing/input.mp4", "owner_id": user.id, "kind": "video",
        "filename": "input.mp4",
    })
    monkeypatch.setattr(routes_process.job_manager, "create_job", lambda *_args, **_kwargs: job)
    monkeypatch.setattr(routes_process.job_manager, "_repository", repository)

    def dispatch(job_id, module_id, *, attempt_id, file_size_bytes):
        uuid.UUID(attempt_id)
        order.append(("dispatch", job_id, attempt_id))
        return Mock(submitted=True, request_id="provider-123", error_code=None)

    monkeypatch.setattr(routes_process, "dispatch_cloud_job", dispatch)

    response = asyncio.run(routes_process.start_processing(
        routes_process.ProcessRequest(video_id=job.video_id, hide_mode="hide_video_1"),
        user,
    ))

    assert [entry[0] for entry in order] == ["prepare", "dispatch", "record"]
    assert order[0][2] == order[1][2] == order[2][2]
    assert order[2][3] == "provider-123"
    assert response["runpod_request_id"] == "provider-123"
