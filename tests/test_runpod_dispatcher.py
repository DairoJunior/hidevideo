from __future__ import annotations

from unittest.mock import Mock, patch

import pytest
import requests

from backend.environment_policy import EnvironmentIsolationError, validate_environment
from backend.runpod.dispatcher import RunPodDispatcher


ATTEMPT_ID = "00000000-0000-0000-0000-000000000099"


def test_dispatcher_is_disabled_when_credentials_are_absent() -> None:
    dispatcher = RunPodDispatcher({"RUNPOD_ENDPOINT_ID": "", "RUNPOD_API_KEY": ""})

    with patch("backend.runpod.dispatcher.requests.post") as post:
        result = dispatcher.submit(
            "00000000-0000-0000-0000-000000000001", "gpu-video",
            attempt_id=ATTEMPT_ID,
        )

    assert result.submitted is False
    assert result.error_code == "disabled"
    post.assert_not_called()


def test_serverless_bridge_readiness_requires_endpoint_credentials_and_bridge() -> None:
    complete = RunPodDispatcher({
        "RUNPOD_ENDPOINT_ID": "endpoint-123",
        "RUNPOD_API_KEY": "secret-token",
        "RUNPOD_BRIDGE_URL": "https://app.example.com",
        "RUNPOD_BRIDGE_SIGNING_SECRET": "bridge-secret",
    })
    missing_bridge = RunPodDispatcher({
        "RUNPOD_ENDPOINT_ID": "endpoint-123",
        "RUNPOD_API_KEY": "secret-token",
    })

    assert complete.serverless_bridge_ready is True
    assert missing_bridge.serverless_bridge_ready is False

    with patch("backend.runpod.dispatcher.requests.post") as post:
        result = missing_bridge.submit(
            "00000000-0000-0000-0000-000000000001", "gpu-video",
            attempt_id=ATTEMPT_ID,
        )

    assert result.submitted is False
    assert result.error_code == "misconfigured"
    post.assert_not_called()


def test_dispatcher_submits_job_to_runpod() -> None:
    response = Mock()
    response.json.return_value = {"id": "runpod-job-1"}
    response.raise_for_status.return_value = None
    environ = {
        "RUNPOD_ENDPOINT_ID": "endpoint-123",
        "RUNPOD_API_KEY": "secret-token",
        "RUNPOD_BRIDGE_URL": "https://app.example.com",
        "RUNPOD_BRIDGE_SIGNING_SECRET": "bridge-secret",
        "RUNPOD_DISPATCH_TIMEOUT_SECONDS": "7",
        "RUNPOD_DISPATCH_RETRIES": "0",
    }
    dispatcher = RunPodDispatcher(environ)

    with (
        patch("backend.runpod.dispatcher.make_claim", return_value="signed-claim"),
        patch("backend.runpod.dispatcher.requests.post", return_value=response) as post,
    ):
        result = dispatcher.submit(
            "00000000-0000-0000-0000-000000000001", worker_class="model-lab",
            attempt_id=ATTEMPT_ID,
        )

    assert result.submitted is True
    assert result.request_id == "runpod-job-1"
    post.assert_called_once_with(
        "https://api.runpod.ai/v2/endpoint-123/run",
        headers={"Authorization": "Bearer secret-token", "Content-Type": "application/json"},
        json={
            "input": {
                "job_id": "00000000-0000-0000-0000-000000000001",
                "attempt_id": "00000000-0000-0000-0000-000000000099",
                "worker_class": "model-lab",
                "bridge_url": "https://app.example.com",
                "bridge_token": "signed-claim",
            }
        },
        timeout=7.0,
    )


def test_dispatcher_retries_timeout() -> None:
    response = Mock()
    response.json.return_value = {"id": "runpod-job-2"}
    response.raise_for_status.return_value = None
    dispatcher = RunPodDispatcher(
        {
                "RUNPOD_ENDPOINT_ID": "endpoint-123",
                "RUNPOD_API_KEY": "secret-token",
                "RUNPOD_BRIDGE_URL": "https://app.example.com",
                "RUNPOD_BRIDGE_SIGNING_SECRET": "bridge-secret",
                "RUNPOD_DISPATCH_RETRIES": "1",
        }
    )

    with patch(
        "backend.runpod.dispatcher.requests.post",
        side_effect=[requests.Timeout("secret-token timeout"), response],
    ) as post:
        result = dispatcher.submit(
            "00000000-0000-0000-0000-000000000001", "gpu-video",
            attempt_id=ATTEMPT_ID,
        )

    assert result.submitted is True
    assert result.request_id == "runpod-job-2"
    assert post.call_count == 2


def test_dispatcher_does_not_return_or_log_api_key(caplog: pytest.LogCaptureFixture) -> None:
    secret = "secret-token"
    dispatcher = RunPodDispatcher(
        {
            "RUNPOD_ENDPOINT_ID": "endpoint-123", "RUNPOD_API_KEY": secret,
            "RUNPOD_BRIDGE_URL": "https://app.example.com",
            "RUNPOD_BRIDGE_SIGNING_SECRET": "bridge-secret",
        }
    )

    with patch(
        "backend.runpod.dispatcher.requests.post",
        side_effect=requests.RequestException(f"failed with {secret}"),
    ):
        result = dispatcher.submit(
            "00000000-0000-0000-0000-000000000001", "gpu-video",
            attempt_id=ATTEMPT_ID,
        )

    assert result.submitted is False
    assert secret not in repr(result)
    assert secret not in caplog.text


def test_production_rejects_partial_runpod_configuration() -> None:
    with pytest.raises(EnvironmentIsolationError):
        validate_environment(
            {
                "HIDEVIDEO_ENVIRONMENT": "production",
                "RUNPOD_ENDPOINT_ID": "endpoint-123",
                "RUNPOD_API_KEY": "",
            }
        )


def test_production_allows_runpod_disabled_configuration() -> None:
    validate_environment(
        {
            "HIDEVIDEO_ENVIRONMENT": "production",
            "RUNPOD_ENDPOINT_ID": "",
            "RUNPOD_API_KEY": "",
        }
    )


def test_dispatcher_selects_large_endpoint_above_threshold() -> None:
    response = Mock()
    response.json.return_value = {"id": "runpod-large"}
    response.raise_for_status.return_value = None
    dispatcher = RunPodDispatcher({
        "RUNPOD_ENDPOINT_ID": "endpoint-standard",
        "RUNPOD_LARGE_ENDPOINT_ID": "endpoint-large",
        "RUNPOD_LARGE_FILE_THRESHOLD_BYTES": "100",
        "RUNPOD_API_KEY": "secret-token",
        "RUNPOD_BRIDGE_URL": "https://app.example.com",
        "RUNPOD_BRIDGE_SIGNING_SECRET": "bridge-secret",
    })

    with patch("backend.runpod.dispatcher.requests.post", return_value=response) as post:
        result = dispatcher.submit(
            "00000000-0000-0000-0000-000000000001",
            "gpu-video",
            attempt_id=ATTEMPT_ID,
            file_size_bytes=101,
        )

    assert result.submitted is True
    assert post.call_args.args[0] == "https://api.runpod.ai/v2/endpoint-large/run"
