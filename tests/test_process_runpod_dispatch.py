from __future__ import annotations

from unittest.mock import Mock, patch

import pytest

from backend.api import routes_process


def test_cloud_dispatch_routes_hv2_with_file_size() -> None:
    submitted = Mock(submitted=True, request_id="runpod-1", error_code=None)

    with patch.object(routes_process, "RunPodDispatcher") as dispatcher_cls:
        dispatcher_cls.return_value.submit.return_value = submitted
        result = routes_process.dispatch_cloud_job(
            "00000000-0000-0000-0000-000000000001",
            "hide_video_2",
            file_size_bytes=1234,
        )

    assert result is submitted
    dispatcher_cls.return_value.submit.assert_called_once_with(
        "00000000-0000-0000-0000-000000000001",
        "gpu-video",
        file_size_bytes=1234,
    )


def test_cloud_dispatch_failure_is_fail_closed() -> None:
    failed = Mock(submitted=False, request_id=None, error_code="request_failed")

    with patch.object(routes_process, "RunPodDispatcher") as dispatcher_cls:
        dispatcher_cls.return_value.submit.return_value = failed
        with pytest.raises(RuntimeError, match="runpod_dispatch_request_failed"):
            routes_process.dispatch_cloud_job("job-1", "hide_video_7")
