import inspect
import json
from io import BytesIO
from unittest.mock import Mock, patch

import pytest
from fastapi import UploadFile
from fastapi.params import Form

from backend.core.job_manager import Job, JobStatus
from backend.runpod.bridge import make_claim


JOB_ID = "00000000-0000-0000-0000-000000000021"
SECRET = "bridge-secret"


def token():
    return make_claim(SECRET, JOB_ID, "gpu-video")


def upload(name, content):
    return UploadFile(filename=name, file=BytesIO(content))


def test_result_json_is_declared_as_multipart_form_field():
    from backend.api.routes_runpod_bridge import complete_job

    parameter = inspect.signature(complete_job).parameters["result_json"]
    assert isinstance(parameter.default, Form)


def test_blocked_result_is_not_marked_completed(tmp_path):
    from backend.api import routes_runpod_bridge

    job = Job(
        job_id=JOB_ID, video_id="video", owner_id="owner",
        status=JobStatus.PROCESSING, workspace_root=tmp_path,
        config={"hide_mode": "hide_video_2"},
    )
    manager = Mock()
    manager.get_job.return_value = job
    manager.repository = Mock()
    manager.repository.finalize_bridge_job.return_value = "blocked"
    with (
        patch.dict("os.environ", {"RUNPOD_BRIDGE_SIGNING_SECRET": SECRET}, clear=False),
        patch.object(routes_runpod_bridge, "job_manager", manager),
    ):
        result = routes_runpod_bridge.complete_job(
            JOB_ID, upload("blocked", b""),
            json.dumps({"terminal_state": "blocked", "reason": "models"}),
            "[]", [], token(),
        )

    assert result["status"] == "blocked"
    manager.repository.finalize_bridge_job.assert_called_once_with(
        JOB_ID, JobStatus.BLOCKED,
        payload={"terminal_state": "blocked", "reason": "models"},
    )
    manager.mark_completed.assert_not_called()


def test_complete_receives_and_registers_variation_artifacts(tmp_path):
    from backend.api import routes_runpod_bridge

    job = Job(
        job_id=JOB_ID, video_id="video", owner_id="owner",
        status=JobStatus.PROCESSING, workspace_root=tmp_path,
        config={"hide_mode": "hide_video_7"},
    )
    manager = Mock()
    manager.get_job.return_value = job
    records = []

    def finalize(_job_id, _status, *, payload, publish):
        records.extend(publish(job))
        return "completed"

    manager.repository.finalize_bridge_job.side_effect = finalize
    manifest = [{"artifact_id": "var01", "filename": "approved-hv7-var01.mp4"}]
    with (
        patch.dict("os.environ", {"RUNPOD_BRIDGE_SIGNING_SECRET": SECRET}, clear=False),
        patch.object(routes_runpod_bridge, "job_manager", manager),
    ):
        result = routes_runpod_bridge.complete_job(
            JOB_ID, upload("output.mp4", b"base"),
            json.dumps({"hide_mode": "hide_video_7"}), json.dumps(manifest),
            [upload("var01.mp4", b"variation")], token(),
        )

    assert result["status"] == "completed"
    assert job.output_video_path.read_bytes() == b"base"
    assert (job.job_dir / "variations" / "var01.mp4").read_bytes() == b"variation"
    assert records[0]["artifact_id"] == "var01"
    assert records[0]["relative_path"] == "variations/var01.mp4"
    assert manager.repository.finalize_bridge_job.call_args.args == (JOB_ID, JobStatus.COMPLETED)
    assert manager.repository.finalize_bridge_job.call_args.kwargs["payload"] == {"hide_mode": "hide_video_7"}


def test_old_executor_reports_missing_validator_without_discarding_video(tmp_path):
    from backend.api import routes_runpod_bridge

    job = Job(
        job_id=JOB_ID, video_id="video", owner_id="owner",
        status=JobStatus.PROCESSING, workspace_root=tmp_path,
        config={"hide_mode": "hide_video_2", "face_validation": True},
    )
    manager = Mock()
    manager.get_job.return_value = job
    manager.repository = Mock()
    manager.repository.finalize_bridge_job.return_value = "completed"
    with (
        patch.dict("os.environ", {"RUNPOD_BRIDGE_SIGNING_SECRET": SECRET}, clear=False),
        patch.object(routes_runpod_bridge, "job_manager", manager),
    ):
        result = routes_runpod_bridge.complete_job(
            JOB_ID, upload("output.mp4", b"base"),
            json.dumps({"hide_mode": "hide_video_2"}), "[]", [], token(),
        )

    assert result["status"] == "completed"
    call = manager.repository.finalize_bridge_job.call_args
    assert call.args == (JOB_ID, JobStatus.COMPLETED)
    assert call.kwargs["payload"]["model_validation"]["face_validator"] == {
        "status": "failed",
        "reason": "worker_result_missing",
    }
    assert callable(call.kwargs["publish"])


def test_incomplete_completed_validator_result_is_failed_without_discarding_video(tmp_path):
    from backend.api import routes_runpod_bridge

    job = Job(
        job_id=JOB_ID, video_id="video", owner_id="owner",
        status=JobStatus.PROCESSING, workspace_root=tmp_path,
        config={"hide_mode": "hide_video_2", "face_validation": True},
    )
    manager = Mock()
    manager.get_job.return_value = job
    manager.repository = Mock()
    manager.repository.finalize_bridge_job.return_value = "completed"
    payload = {
        "hide_mode": "hide_video_2",
        "model_validation": {"face_validator": {"status": "completed"}},
    }
    with (
        patch.dict("os.environ", {"RUNPOD_BRIDGE_SIGNING_SECRET": SECRET}, clear=False),
        patch.object(routes_runpod_bridge, "job_manager", manager),
    ):
        result = routes_runpod_bridge.complete_job(
            JOB_ID, upload("output.mp4", b"base"), json.dumps(payload), "[]", [], token(),
        )

    assert result["status"] == "completed"
    call = manager.repository.finalize_bridge_job.call_args
    assert call.kwargs["payload"]["model_validation"]["face_validator"] == {
        "status": "failed",
        "reason": "invalid_worker_result",
    }
    assert callable(call.kwargs["publish"])


def test_completed_validator_result_with_sampled_metrics_is_preserved(tmp_path):
    from backend.api import routes_runpod_bridge

    job = Job(
        job_id=JOB_ID, video_id="video", owner_id="owner",
        status=JobStatus.PROCESSING, workspace_root=tmp_path,
        config={"hide_mode": "hide_video_7", "face_validation": True},
    )
    manager = Mock()
    manager.get_job.return_value = job
    manager.repository = Mock()
    manager.repository.finalize_bridge_job.return_value = "completed"
    validator = {
        "status": "completed", "reason": "", "model_id": "insightface/antelopev2",
        "comparison_outcome": "no_comparable_faces", "sampled_frames": 8,
        "source_faces": 0, "output_faces": 0, "comparable_faces": 0,
        "mean_cosine_similarity": None,
    }
    payload = {"model_validation": {"face_validator": validator}}
    with (
        patch.dict("os.environ", {"RUNPOD_BRIDGE_SIGNING_SECRET": SECRET}, clear=False),
        patch.object(routes_runpod_bridge, "job_manager", manager),
    ):
        routes_runpod_bridge.complete_job(
            JOB_ID, upload("output.mp4", b"base"), json.dumps(payload), "[]", [], token(),
        )

    call = manager.repository.finalize_bridge_job.call_args
    assert call.kwargs["payload"]["model_validation"]["face_validator"] == validator


@pytest.mark.parametrize("changes", [
    {"model_id": "unexpected/model"},
    {"comparison_outcome": "measured", "comparable_faces": 0, "mean_cosine_similarity": None},
    {"comparison_outcome": "no_comparable_faces", "comparable_faces": 0, "mean_cosine_similarity": 0.5},
    {"sampled_frames": 2, "source_faces": 3, "output_faces": 3, "comparable_faces": 3},
    {"source_faces": 0, "output_faces": 1, "comparable_faces": 1},
    {"mean_cosine_similarity": float("nan")},
    {"mean_cosine_similarity": float("inf")},
    {"mean_cosine_similarity": 10**400},
    {"mean_cosine_similarity": 1.01},
    {"mean_cosine_similarity": -1.01},
])
def test_validator_rejects_inconsistent_completed_metrics(changes):
    from backend.api.routes_runpod_bridge import _valid_face_validation_result

    validator = {
        "status": "completed", "reason": "", "model_id": "insightface/antelopev2",
        "comparison_outcome": "measured", "sampled_frames": 8,
        "source_faces": 1, "output_faces": 1, "comparable_faces": 1,
        "mean_cosine_similarity": 0.75,
    }
    validator.update(changes)

    assert _valid_face_validation_result(validator) is False


@pytest.mark.parametrize("validator", [
    {
        "status": "completed", "reason": "", "model_id": "insightface/antelopev2",
        "comparison_outcome": "measured", "sampled_frames": 8,
        "source_faces": 2, "output_faces": 3, "comparable_faces": 2,
        "mean_cosine_similarity": -0.25,
    },
    {
        "status": "completed", "reason": "", "model_id": "insightface/antelopev2",
        "comparison_outcome": "no_comparable_faces", "sampled_frames": 8,
        "source_faces": 0, "output_faces": 1, "comparable_faces": 0,
        "mean_cosine_similarity": None,
    },
])
def test_validator_accepts_consistent_completed_metrics(validator):
    from backend.api.routes_runpod_bridge import _valid_face_validation_result

    assert _valid_face_validation_result(validator) is True


def test_requested_validator_rejects_not_requested_skip_but_accepts_visible_unavailability():
    from backend.api.routes_runpod_bridge import _valid_face_validation_result

    assert _valid_face_validation_result({
        "status": "skipped", "reason": "not_requested",
        "model_id": "insightface/antelopev2",
    }) is False
    assert _valid_face_validation_result({
        "status": "skipped", "reason": "artifact_missing",
        "model_id": "insightface/antelopev2",
    }) is True


def test_hv7_audio_endpoint_returns_only_owned_mp3(tmp_path):
    from backend.api import routes_runpod_bridge

    audio = tmp_path / "layer.mp3"
    audio.write_bytes(b"mp3")
    job = Job(
        job_id=JOB_ID, video_id="video", owner_id="owner",
        status=JobStatus.PROCESSING, workspace_root=tmp_path,
        config={"hide_mode": "hide_video_7", "hv7_audio_upload_id": "audio-1"},
    )
    manager = Mock()
    manager.get_job.return_value = job
    store = Mock()
    store.get_file.return_value = {
        "path": str(audio), "owner_id": "owner", "kind": "audio",
        "filename": "layer.mp3", "state": "available",
    }
    with (
        patch.dict("os.environ", {"RUNPOD_BRIDGE_SIGNING_SECRET": SECRET}, clear=False),
        patch.object(routes_runpod_bridge, "job_manager", manager),
        patch.object(routes_runpod_bridge, "file_store", store),
    ):
        response = routes_runpod_bridge.download_hv7_audio(JOB_ID, token())

    assert response.path == audio
