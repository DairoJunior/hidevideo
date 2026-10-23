import asyncio
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from backend.api import routes_process
from backend.api.routes_process import (
    ProcessRequest,
    build_job_config,
)
from backend.auth.models import User
from backend.core.job_manager import Job

AUDIO_ID = "00000000-0000-0000-0000-000000000011"


def hv7_request(**overrides):
    values = {
        "video_id": "video-1",
        "hide_mode": "hide_video_7",
        "hv7_audio_upload_id": AUDIO_ID,
        "hv7_lfe_gain_mode": "attenuated",
    }
    values.update(overrides)
    return ProcessRequest(**values)


def test_hv7_requires_mp3_and_accepts_hv2_variations():
    request = hv7_request(
        hv2_variation_mode="automatic",
        hv2_variation_count=5,
    )

    config = build_job_config(request, is_admin=False)

    assert config["hv7_audio_upload_id"] == AUDIO_ID
    assert config["hv2_variation_mode"] == "automatic"
    assert config["hv2_variation_count"] == 5
    assert "_hv2_variation_seed" in config


def test_hv7_requires_secondary_audio_identifier():
    with pytest.raises(ValidationError, match="HV7 requires an MP3 upload"):
        ProcessRequest(video_id="video-1", hide_mode="hide_video_7")


@pytest.mark.parametrize("gain_db", [-48, -18, -7, 0])
def test_lfe_gain_db_is_preserved_for_regular_and_admin_users(gain_db):
    request = hv7_request(hv7_lfe_gain_db=gain_db)

    assert build_job_config(request, is_admin=False)["hv7_lfe_gain_db"] == gain_db
    assert build_job_config(request, is_admin=True)["hv7_lfe_gain_db"] == gain_db


def test_numeric_lfe_gain_takes_priority_and_legacy_jobs_are_converted():
    numeric = build_job_config(
        hv7_request(hv7_lfe_gain_db=-7, hv7_lfe_gain_mode="original"),
        is_admin=False,
    )
    attenuated = build_job_config(hv7_request(hv7_lfe_gain_mode="attenuated"))
    original = build_job_config(hv7_request(hv7_lfe_gain_mode="original"))

    assert numeric["hv7_lfe_gain_db"] == -7
    assert attenuated["hv7_lfe_gain_db"] == -18
    assert original["hv7_lfe_gain_db"] == 0


@pytest.mark.parametrize("gain_db", [-49, 1])
def test_lfe_gain_db_rejects_values_outside_safe_range(gain_db):
    with pytest.raises(ValidationError):
        hv7_request(hv7_lfe_gain_db=gain_db)

def test_hv7_accepts_the_same_robust_signature_profiles_as_hv2():
    config = build_job_config(
        hv7_request(hv2_robustness="lsb_dct"),
        is_admin=True,
    )

    assert config["hv2_signature_profile"]["name"] == "lsb_dct"


def test_hv7_persists_independent_face_validation_for_admin():
    config = build_job_config(
        hv7_request(face_validation=True),
        is_admin=True,
    )

    assert config["face_validation"] is True


def test_hv7_rejects_old_audio_laboratory_fields():
    with pytest.raises(ValidationError, match="fields are not allowed"):
        ProcessRequest.model_validate({
            "video_id": "video-1",
            "hide_mode": "hide_video_7",
            "hv7_audio_upload_id": AUDIO_ID,
            "hv7_audio_profile": "balanced",
        })


def test_other_modules_do_not_require_hv7_audio():
    request = ProcessRequest(video_id="video-1", hide_mode="hide_video_2")
    assert request.hv7_audio_upload_id is None


def test_resolve_hv7_audio_accepts_owned_available_decodable_mp3(monkeypatch):
    user = User(id="owner-1", username="owner", password_hash="hash")
    record = {
        "upload_id": AUDIO_ID,
        "owner_id": "owner-1",
        "state": "available",
        "kind": "audio",
        "filename": "track.mp3",
        "media_facts": {"audio_streams": 1, "format_name": "mp3"},
    }
    monkeypatch.setattr(routes_process.file_store, "get_file", lambda _upload_id: record)

    assert routes_process.resolve_hv7_audio_upload(AUDIO_ID, user) is record


@pytest.mark.parametrize(
    ("changes", "status_code"),
    [
        ({"owner_id": "owner-2"}, 404),
        ({"state": "pending"}, 400),
        ({"filename": "track.wav"}, 400),
        ({"kind": "video"}, 400),
        ({"media_facts": {"audio_streams": 0}}, 400),
        ({"media_facts": {"audio_streams": 1, "codec": "aac"}}, 400),
    ],
)
def test_resolve_hv7_audio_rejects_invalid_secondary_upload(monkeypatch, changes, status_code):
    user = User(id="owner-1", username="owner", password_hash="hash")
    record = {
        "upload_id": AUDIO_ID,
        "owner_id": "owner-1",
        "state": "available",
        "kind": "audio",
        "filename": "track.mp3",
        "media_facts": {"audio_streams": 1, "format_name": "mp3"},
        **changes,
    }
    monkeypatch.setattr(routes_process.file_store, "get_file", lambda _upload_id: record)

    with pytest.raises(HTTPException) as raised:
        routes_process.resolve_hv7_audio_upload(AUDIO_ID, user)

    assert raised.value.status_code == status_code


@pytest.mark.parametrize("media_kind", ["image", "audio", "face_reference"])
def test_hv7_rejects_non_video_primary_media(media_kind):
    with pytest.raises(HTTPException) as raised:
        routes_process.validate_primary_media_kind("hide_video_7", media_kind)

    assert raised.value.status_code == 400


def test_hv7_accepts_video_primary_media():
    routes_process.validate_primary_media_kind("hide_video_7", "video")


@pytest.mark.parametrize("module", ["hide_video_2", "hide_video_7"])
def test_build_config_persists_normalized_processor_requirements(module):
    values = {"video_id": "video-1", "hide_mode": module, "ocr_attack": True,
              "face_attack": True, "face_ensemble": True}
    if module == "hide_video_7":
        values["hv7_audio_upload_id"] = AUDIO_ID
    config = build_job_config(ProcessRequest(**values), is_admin=True)
    assert config["_required_model_capabilities"] == [
        "ocr_processor", "face_processor", "face_ensemble_processor",
    ]


@pytest.mark.parametrize("module", ["hide_video_2", "hide_video_7"])
def test_route_rejects_missing_capability_before_creating_job(monkeypatch, tmp_path, module):
    user = User(id="owner-1", username="owner", password_hash="hash", role="admin")
    monkeypatch.setattr(routes_process, "USE_DISTRIBUTED_WORKERS", False)
    monkeypatch.setattr(routes_process, "is_desktop_runtime", lambda: True)
    monkeypatch.setenv("ADVERSARIAL_VIDEO_MODEL_DIR", str(tmp_path))
    monkeypatch.setattr(routes_process.file_store, "get_file", lambda _: {
        "path": str(tmp_path / "input.mp4"), "owner_id": user.id, "kind": "video",
    })
    monkeypatch.setattr(routes_process, "resolve_hv7_audio_upload", lambda *_: {})
    create_job = Mock(side_effect=AssertionError("unavailable capability must not create a job"))
    monkeypatch.setattr(routes_process.job_manager, "create_job", create_job)
    values = {"video_id": "video-1", "hide_mode": module, "ocr_attack": True}
    if module == "hide_video_7":
        values["hv7_audio_upload_id"] = AUDIO_ID

    with pytest.raises(HTTPException) as raised:
        asyncio.run(routes_process.start_processing(ProcessRequest(**values), user))

    assert raised.value.status_code == 409
    assert raised.value.detail == {
        "message": "A proteção selecionada ainda não está disponível neste ambiente.",
        "capabilities": ["ocr_processor"],
    }
    assert str(tmp_path) not in str(raised.value.detail)
    create_job.assert_not_called()


def test_local_hv7_pipeline_injects_secondary_path_only_during_run(monkeypatch, tmp_path):
    audio_path = tmp_path / "layer.mp3"
    audio_path.write_bytes(b"mp3")
    job = Job(
        job_id="job-1",
        video_id="video-1",
        owner_id="owner-1",
        config={"hide_mode": "hide_video_7", "hv7_audio_upload_id": AUDIO_ID},
    )
    observed = {}

    monkeypatch.setattr(routes_process.job_manager, "get_job", lambda _job_id: job)
    monkeypatch.setattr(routes_process.job_manager, "mark_processing", lambda _job_id: None)
    monkeypatch.setattr(routes_process.job_manager, "mark_failed", lambda *_args: None)
    monkeypatch.setattr(routes_process.file_store, "get_file", lambda _upload_id: {
        "path": str(audio_path),
        "owner_id": "owner-1",
        "state": "available",
        "kind": "audio",
        "filename": "layer.mp3",
        "media_facts": {"audio_streams": 1, "format_name": "mp3"},
    })

    from backend.pipeline import orchestrator
    monkeypatch.setattr(
        orchestrator,
        "run_pipeline",
        lambda received, *_args, **_kwargs: observed.update(
            audio_path=received.config["_hv7_audio_path"],
            audio_bytes=Path(received.config["_hv7_audio_path"]).read_bytes(),
        ),
    )

    routes_process._run_pipeline_sync(job.job_id, str(tmp_path / "video.mp4"), job.config)

    assert observed["audio_path"] != str(audio_path)
    assert observed["audio_bytes"] == b"mp3"
    assert "_hv7_audio_path" not in job.config
