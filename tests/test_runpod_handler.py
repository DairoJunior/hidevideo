import json
import os
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
import requests

from backend.runpod.bridge import make_claim


JOB_ID = "00000000-0000-0000-0000-000000000020"
SECRET = "bridge-secret"
ATTEMPT_ID = "00000000-0000-0000-0000-000000000023"


def _event(worker_class="gpu-video", token=None):
    return {"input": {
        "job_id": JOB_ID,
        "attempt_id": ATTEMPT_ID,
        "worker_class": worker_class,
        "bridge_url": "https://app.hidevideo.win",
        "bridge_token": token or make_claim(
            SECRET, JOB_ID, worker_class, ATTEMPT_ID,
        ),
    }}


def test_valid_signed_input_runs_pipeline_and_completes_bridge(tmp_path):
    from backend.runpod import handler

    metadata = Mock()
    metadata.raise_for_status.return_value = None
    metadata.json.return_value = {
        "video_id": "video-1",
        "owner_id": "owner-1",
        "attempt_id": ATTEMPT_ID,
        "worker_class": "gpu-video",
        "config": {"hide_mode": "hide_video_2"},
    }
    source = Mock()
    source.raise_for_status.return_value = None
    source.iter_content.return_value = [b"video-bytes"]
    source.__enter__ = Mock(return_value=source)
    source.__exit__ = Mock(return_value=False)
    completed = Mock()
    completed.raise_for_status.return_value = None
    completed.json.return_value = {"status": "completed"}

    def run_pipeline(job, _source, **kwargs):
        assert kwargs["manage_job_lifecycle"] is False
        assert callable(kwargs["progress_callback"])
        kwargs["progress_callback"](25, "protecting")
        job.output_video_path.parent.mkdir(parents=True, exist_ok=True)
        job.output_video_path.write_bytes(b"processed")
        return {"output_path": str(job.output_video_path)}

    with (
        patch.dict(os.environ, {
            "RUNPOD_BRIDGE_SIGNING_SECRET": SECRET,
            "HIDEVIDEO_WORKER_WORKSPACE": str(tmp_path),
        }, clear=False),
        patch.object(handler.requests, "get", side_effect=[metadata, source]),
        patch.object(handler.requests, "post", return_value=completed) as post,
        patch.object(handler, "run_pipeline", side_effect=run_pipeline),
        patch.object(handler, "_configure_worker_environment"),
    ):
        result = handler.handle(_event())

    assert result == {"status": "completed", "job_id": JOB_ID}
    assert post.call_args.args[0].endswith(f"/jobs/{JOB_ID}/complete")
    assert any(call.args[0].endswith(f"/jobs/{JOB_ID}/progress") for call in post.call_args_list)


def test_image_worker_uploads_the_returned_image_instead_of_video_fallback(tmp_path):
    from backend.runpod import handler

    metadata = _response(200, {
        "video_id": "image-1", "owner_id": "owner-1",
        "attempt_id": ATTEMPT_ID, "worker_class": "model-lab",
        "config": {"hide_mode": "hide_image_1"},
    })
    source = _response(200, "image-bytes")
    sent = {}

    def run_pipeline(job, _source, **_kwargs):
        job.output_image_path.write_bytes(b"processed-image")
        return {"output_image": str(job.output_image_path), "is_image": True}

    def post(url, **kwargs):
        if url.endswith("/complete"):
            output = dict(kwargs["files"])["output"][1]
            sent["name"] = dict(kwargs["files"])["output"][0]
            sent["bytes"] = output.read()
            sent["result"] = json.loads(kwargs["data"]["result_json"])
        return _response(200, {"status": "completed"})

    with (
        patch.dict(os.environ, {
            "RUNPOD_BRIDGE_SIGNING_SECRET": SECRET,
            "HIDEVIDEO_WORKER_WORKSPACE": str(tmp_path),
        }, clear=False),
        patch.object(handler.requests, "get", side_effect=[metadata, source]),
        patch.object(handler.requests, "post", side_effect=post),
        patch.object(handler, "run_pipeline", side_effect=run_pipeline),
        patch.object(handler, "preflight_process_capabilities"),
        patch.object(handler, "_configure_worker_environment"),
    ):
        result = handler.handle(_event(worker_class="model-lab"))

    assert result == {"status": "completed", "job_id": JOB_ID}
    assert sent["name"] == "output.png"
    assert sent["bytes"] == b"processed-image"
    assert "output_image" not in sent["result"]
    assert "output_video" not in sent["result"]
    assert "output_path" not in sent["result"]


def test_progress_reporter_throttles_but_sends_stage_point_and_time_changes():
    from backend.runpod.handler import BridgeProgressReporter

    now = [0.0]
    sent = []

    class Response:
        status_code = 200

        @staticmethod
        def raise_for_status():
            return None

    def post(url, **kwargs):
        sent.append((url, kwargs["json"]))
        return Response()

    reporter = BridgeProgressReporter(
        f"https://app.hidevideo.win/api/internal/runpod/jobs/{JOB_ID}",
        {"X-HideVideo-Bridge-Token": "opaque"},
        ATTEMPT_ID,
        clock=lambda: now[0],
        post=post,
    )

    reporter(10, "preparing")
    now[0] = 0.1
    reporter(10.5, "preparing")
    now[0] = 0.2
    reporter(11, "preparing")
    reporter(11, "encoding")
    now[0] = 2.3
    reporter(11, "encoding")
    reporter(100, "complete")

    assert [payload["progress"] for _url, payload in sent] == [10, 11, 11, 11, 99]
    assert [payload["stage"] for _url, payload in sent] == [
        "preparing", "preparing", "encoding", "encoding", "complete",
    ]
    assert all(payload["attempt_id"] == ATTEMPT_ID for _url, payload in sent)


def test_progress_reporter_compares_against_effective_integer_progress():
    from backend.runpod.handler import BridgeProgressReporter

    now = [0.0]
    sent = []

    def post(_url, **kwargs):
        sent.append(kwargs["json"]["progress"])
        return _response(200, {})

    reporter = BridgeProgressReporter(
        f"https://app.hidevideo.win/api/internal/runpod/jobs/{JOB_ID}",
        {"X-HideVideo-Bridge-Token": "opaque"},
        ATTEMPT_ID,
        clock=lambda: now[0],
        post=post,
    )

    reporter(10, "encoding")
    now[0] = 2.1
    reporter(10.5, "encoding")
    now[0] = 2.2
    reporter(11, "encoding")

    assert sent == [10, 10, 11]


def test_progress_reporter_ignores_transient_network_failure_and_retries():
    from backend.runpod.handler import BridgeProgressReporter

    calls = []

    def post(_url, **kwargs):
        calls.append(kwargs["json"])
        if len(calls) == 1:
            raise requests.ConnectionError("temporary outage")
        return _response(200, {})

    reporter = BridgeProgressReporter(
        f"https://app.hidevideo.win/api/internal/runpod/jobs/{JOB_ID}",
        {"X-HideVideo-Bridge-Token": "opaque"},
        ATTEMPT_ID,
        clock=lambda: 0.0,
        post=post,
    )

    reporter(25, "encoding")
    reporter(25, "encoding")

    assert [payload["progress"] for payload in calls] == [25, 25]


def test_progress_reporter_raises_dedicated_error_for_stale_attempt():
    from backend.runpod.handler import BridgeProgressReporter, StaleRunPodAttempt

    reporter = BridgeProgressReporter(
        f"https://app.hidevideo.win/api/internal/runpod/jobs/{JOB_ID}",
        {"X-HideVideo-Bridge-Token": "opaque"},
        ATTEMPT_ID,
        post=lambda *_args, **_kwargs: _response(409, {"detail": "stale_attempt"}),
    )

    with pytest.raises(StaleRunPodAttempt):
        reporter(25, "encoding")


def test_hv7_downloads_secondary_audio_before_pipeline(tmp_path):
    from backend.runpod import handler

    metadata = Mock()
    metadata.raise_for_status.return_value = None
    metadata.json.return_value = {
        "video_id": "video-1", "owner_id": "owner-1",
        "attempt_id": ATTEMPT_ID,
        "worker_class": "gpu-video",
        "config": {
            "hide_mode": "hide_video_7", "hv7_audio_upload_id": "audio-1",
        },
    }
    source = Mock()
    source.raise_for_status.return_value = None
    source.iter_content.return_value = [b"video-bytes"]
    source.__enter__ = Mock(return_value=source)
    source.__exit__ = Mock(return_value=False)
    audio = Mock()
    audio.raise_for_status.return_value = None
    audio.iter_content.return_value = [b"mp3-bytes"]
    audio.__enter__ = Mock(return_value=audio)
    audio.__exit__ = Mock(return_value=False)
    completed = Mock()
    completed.raise_for_status.return_value = None
    completed.json.return_value = {"status": "completed"}

    def run_pipeline(job, _source, **_kwargs):
        staged = job.config.get("_hv7_audio_path")
        assert staged and os.path.exists(staged)
        assert Path(staged).read_bytes() == b"mp3-bytes"
        job.output_video_path.write_bytes(b"processed")
        variation = job.job_dir / "variations" / "var01.mp4"
        variation.parent.mkdir(parents=True, exist_ok=True)
        variation.write_bytes(b"variation")
        return {
            "output_path": str(job.output_video_path),
            "artifacts": [{
                "artifact_id": "var01", "filename": "approved-hv7-var01.mp4",
                "path": str(variation),
            }],
        }

    with (
        patch.dict(os.environ, {
            "RUNPOD_BRIDGE_SIGNING_SECRET": SECRET,
            "HIDEVIDEO_WORKER_WORKSPACE": str(tmp_path),
        }, clear=False),
        patch.object(handler.requests, "get", side_effect=[metadata, source, audio]) as get,
        patch.object(handler.requests, "post", return_value=completed) as post,
        patch.object(handler, "run_pipeline", side_effect=run_pipeline),
        patch.object(handler, "preflight_process_capabilities"),
        patch.object(handler, "_configure_worker_environment"),
    ):
        result = handler.handle(_event())

    assert result == {"status": "completed", "job_id": JOB_ID}
    assert get.call_args_list[2].args[0].endswith(f"/jobs/{JOB_ID}/audio")
    assert json.loads(post.call_args.kwargs["data"]["artifact_manifest_json"]) == [{
        "artifact_id": "var01", "filename": "approved-hv7-var01.mp4",
    }]
    assert [field for field, _value in post.call_args.kwargs["files"]] == [
        "output", "artifacts",
    ]


def test_missing_input_is_rejected():
    from backend.runpod import handler

    assert handler.handle({}) == {"status": "error", "error": "invalid_input"}


def test_invalid_job_id_is_rejected():
    from backend.runpod import handler

    assert handler.handle({"input": {"job_id": "not-a-uuid"}}) == {
        "status": "error", "error": "invalid_job_id",
    }


def test_unsupported_worker_class_is_rejected():
    from backend.runpod import handler

    with patch.dict(os.environ, {"RUNPOD_BRIDGE_SIGNING_SECRET": SECRET}, clear=False):
        result = handler.handle(_event(worker_class="unknown"))

    assert result == {"status": "error", "error": "invalid_bridge_config"}


def test_invalid_bridge_token_is_rejected_by_server_without_failure_callback(tmp_path):
    from backend.runpod import handler

    unauthorized = requests.Response()
    unauthorized.status_code = 401
    unauthorized._content = b'{"detail":"invalid_bridge_token"}'
    with (
        patch.dict(os.environ, {"HIDEVIDEO_WORKER_WORKSPACE": str(tmp_path)}, clear=False),
        patch.object(handler.requests, "get", return_value=unauthorized),
        patch.object(handler.requests, "post") as post,
    ):
        result = handler.handle(_event(token="invalid"))

    assert result["status"] == "error"
    post.assert_not_called()


def _response(status, payload):
    response = requests.Response()
    response.status_code = status
    response._content = json.dumps(payload).encode()
    response._content_consumed = True
    return response


@pytest.fixture
def opaque_worker(tmp_path, monkeypatch):
    from backend.runpod import handler

    monkeypatch.setenv("RUNPOD_BRIDGE_SIGNING_SECRET", SECRET)
    monkeypatch.setenv("HIDEVIDEO_WORKER_WORKSPACE", str(tmp_path))
    monkeypatch.setattr(handler, "_configure_worker_environment", lambda *_: None)
    metadata = _response(200, {"video_id": "source", "owner_id": "owner",
                               "attempt_id": ATTEMPT_ID,
                               "worker_class": "gpu-video", "config": {"hide_mode": "hide_video_2"}})
    source = _response(200, "source-bytes")
    monkeypatch.setattr(handler.requests, "get", Mock(side_effect=[metadata, source]))

    def pipeline(job, _source, **_kwargs):
        job.output_video_path.write_bytes(b"output")
        return {"output_path": str(job.output_video_path)}

    monkeypatch.setattr(handler, "run_pipeline", pipeline)
    return handler


def test_worker_uses_opaque_credential_without_hmac_secret(opaque_worker, monkeypatch):
    monkeypatch.delenv("RUNPOD_BRIDGE_SIGNING_SECRET", raising=False)
    sent = []

    def post(url, **kwargs):
        sent.append((url, kwargs["headers"]))
        return _response(200, {"status": "completed"})

    monkeypatch.setattr(opaque_worker.requests, "post", post)
    result = opaque_worker.handle(_event(token="opaque-server-issued-credential"))
    assert result == {"status": "completed", "job_id": JOB_ID}
    assert sent == [(f"https://app.hidevideo.win/api/internal/runpod/jobs/{JOB_ID}/complete",
                     {"X-HideVideo-Bridge-Token": "opaque-server-issued-credential"})]


def test_worker_uses_server_validated_class_not_unsigned_input(opaque_worker, monkeypatch):
    configure = Mock()
    monkeypatch.setattr(opaque_worker, "_configure_worker_environment", configure)
    monkeypatch.setattr(opaque_worker.requests, "post", lambda *_args, **_kwargs:
                        _response(200, {"status": "completed"}))
    assert opaque_worker.handle(_event(worker_class="cpu-video"))["status"] == "completed"
    configure.assert_called_once_with(0, "gpu-video")


@pytest.mark.parametrize("state", ["processing", "completed", "blocked", "failed", "cancelled", "expired", "interrupted"])
def test_replayed_terminal_claim_does_not_report_failure(opaque_worker, monkeypatch, state):
    monkeypatch.setattr(opaque_worker.requests, "get", lambda *_args, **_kwargs:
                        _response(409, {"detail": f"job_{state}"}))
    sent = []
    monkeypatch.setattr(opaque_worker.requests, "post", lambda url, **kwargs: sent.append(url))
    result = opaque_worker.handle(_event())
    assert result == {"status": state, "job_id": JOB_ID}
    assert sent == []


@pytest.mark.parametrize("failure", [requests.Timeout, requests.ConnectionError, ValueError])
def test_ambiguous_completion_never_sends_failure(opaque_worker, monkeypatch, failure):
    sent = []

    def post(url, **kwargs):
        sent.append(url)
        if failure is ValueError:
            response = _response(200, {})
            response._content = b'not-json'
            return response
        raise failure("response lost")

    monkeypatch.setattr(opaque_worker.requests, "post", post)
    result = opaque_worker.handle(_event())
    assert result == {"status": "unknown", "error": "bridge_completion_unconfirmed", "job_id": JOB_ID}
    assert sent == [f"https://app.hidevideo.win/api/internal/runpod/jobs/{JOB_ID}/complete"]


def test_terminal_conflict_on_completion_never_sends_failure(opaque_worker, monkeypatch):
    post = Mock(return_value=_response(409, {"detail": "job_completed"}))
    monkeypatch.setattr(opaque_worker.requests, "post", post)
    result = opaque_worker.handle(_event())
    assert result["status"] not in {"error", "failed"}
    assert post.call_count == 1
    assert post.call_args.args[0].endswith("/complete")


def test_definite_completion_rejection_reports_failure_instead_of_stalling(
    opaque_worker, monkeypatch,
):
    sent = []

    def post(url, **_kwargs):
        sent.append(url)
        if url.endswith("/complete"):
            return _response(400, {"detail": "invalid_artifact_manifest"})
        return _response(200, {"status": "failed"})

    monkeypatch.setattr(opaque_worker.requests, "post", post)
    result = opaque_worker.handle(_event())

    assert result == {"status": "error", "error": "bridge_execution_failed", "job_id": JOB_ID}
    assert sent == [
        f"https://app.hidevideo.win/api/internal/runpod/jobs/{JOB_ID}/complete",
        f"https://app.hidevideo.win/api/internal/runpod/jobs/{JOB_ID}/fail",
    ]


def test_definite_pipeline_failure_reports_failure_after_claim(opaque_worker, monkeypatch):
    def pipeline(*_args, **_kwargs):
        raise RuntimeError("processing failed")

    sent = []
    monkeypatch.setattr(opaque_worker, "run_pipeline", pipeline)
    monkeypatch.setattr(opaque_worker.requests, "post", lambda url, **kwargs:
                        sent.append(url) or _response(200, {"status": "failed"}))
    assert opaque_worker.handle(_event())["status"] == "error"
    assert sent == [f"https://app.hidevideo.win/api/internal/runpod/jobs/{JOB_ID}/fail"]


def test_stale_progress_aborts_worker_without_complete_or_fail(opaque_worker, monkeypatch):
    sent = []

    def pipeline(_job, _source, **kwargs):
        kwargs["progress_callback"](25, "encoding")
        pytest.fail("stale progress callback must abort the pipeline")

    def post(url, **_kwargs):
        sent.append(url)
        assert url.endswith("/progress")
        return _response(409, {"detail": "stale_attempt"})

    monkeypatch.setattr(opaque_worker, "run_pipeline", pipeline)
    monkeypatch.setattr(opaque_worker.requests, "post", post)

    assert opaque_worker.handle(_event()) == {
        "status": "stale_attempt", "job_id": JOB_ID,
    }
    assert sent == [f"https://app.hidevideo.win/api/internal/runpod/jobs/{JOB_ID}/progress"]
