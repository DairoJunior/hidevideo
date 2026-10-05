from __future__ import annotations

import asyncio
from unittest.mock import Mock, patch

from backend.api import routes_process


def test_cloud_dispatch_runs_in_background_and_returns_result() -> None:
    submitted = Mock(submitted=True, request_id="runpod-1", error_code=None)

    async def exercise():
        with patch.object(routes_process, "RunPodDispatcher") as dispatcher_cls:
            dispatcher_cls.return_value.submit.return_value = submitted
            result = await routes_process._dispatch_runpod_job(
                "00000000-0000-0000-0000-000000000001"
            )
        return result, dispatcher_cls

    result, dispatcher_cls = asyncio.run(exercise())
    assert result is submitted
    dispatcher_cls.return_value.submit.assert_called_once_with(
        "00000000-0000-0000-0000-000000000001", worker_class="model-lab"
    )


def test_dispatch_failure_does_not_raise_or_change_job_state() -> None:
    failed = Mock(submitted=False, request_id=None, error_code="request_failed")

    async def exercise():
        with patch.object(routes_process, "RunPodDispatcher") as dispatcher_cls:
            dispatcher_cls.return_value.submit.return_value = failed
            return await routes_process._dispatch_runpod_job(
                "00000000-0000-0000-0000-000000000001"
            )

    result = asyncio.run(exercise())
    assert result is failed


def test_disabled_dispatch_is_a_noop_result() -> None:
    disabled = Mock(submitted=False, request_id=None, error_code="disabled")

    async def exercise():
        with patch.object(routes_process, "RunPodDispatcher") as dispatcher_cls:
            dispatcher_cls.return_value.submit.return_value = disabled
            return await routes_process._dispatch_runpod_job(
                "00000000-0000-0000-0000-000000000001"
            )

    result = asyncio.run(exercise())
    assert result.error_code == "disabled"


def test_schedule_helper_detaches_dispatch_task() -> None:
    marker = object()
    with patch.object(routes_process.asyncio, "create_task", return_value=marker) as create_task:
        result = routes_process._schedule_runpod_dispatch("job-1")
    assert result is marker
    create_task.assert_called_once()
    create_task.call_args.args[0].close()
