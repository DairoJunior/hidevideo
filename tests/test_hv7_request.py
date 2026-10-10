import asyncio
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from backend.api import routes_process
from backend.api.routes_process import ProcessRequest, build_job_config, start_processing
from backend.auth.models import User
from backend.core.job_manager import JobStatus

SECONDARY_ID = "e17f4df2-dbd9-413a-8642-bbc132cbbf4a"


def hv7_request(**fields):
    return ProcessRequest(video_id="video-1", hide_mode="hide_video_7", **{
        "hv7_audio_upload_id": SECONDARY_ID, **fields,
    })


def test_hv7_requires_secondary_upload_id():
    with pytest.raises(ValidationError):
        ProcessRequest(video_id="video-1", hide_mode="hide_video_7")


@pytest.mark.parametrize("upload_id", ["", "   "])
def test_hv7_rejects_empty_secondary_upload_id(upload_id):
    with pytest.raises(ValidationError):
        hv7_request(hv7_audio_upload_id=upload_id)


@pytest.mark.parametrize("upload_id", ["not-a-uuid", "audio-1", "12345678"])
def test_hv7_rejects_malformed_secondary_upload_uuid(upload_id):
    with pytest.raises(ValidationError):
        hv7_request(hv7_audio_upload_id=upload_id)


@pytest.mark.parametrize("upload_id", [
    SECONDARY_ID.upper(), SECONDARY_ID.replace("-", ""), "{" + SECONDARY_ID + "}",
])
def test_hv7_persists_canonical_secondary_upload_uuid(upload_id):
    config = build_job_config(hv7_request(hv7_audio_upload_id=upload_id))
    assert config["hv7_audio_upload_id"] == SECONDARY_ID


@pytest.mark.parametrize("fields", [
    {"hv7_lfe_gain_mode": "boosted"}, {"hv7_audio_path": "/private/audio.mp3"},
    {"object_key": "uploads/private.mp3"}, {"hv7_audio_profile": "balanced"},
    {"hv7_ab_layout": "dual_track"}, {"hv6_visual_enabled": True},
    {"_hv2_variation_seed": 1},
])
def test_hv7_rejects_unknown_and_legacy_fields(fields):
    with pytest.raises(ValidationError):
        hv7_request(**fields)


@pytest.mark.parametrize("is_admin,gain,want", [
    (False, "original", "attenuated"), (False, "attenuated", "attenuated"),
    (True, "original", "original"), (True, "attenuated", "attenuated"),
])
def test_hv7_gain_is_role_normalized(is_admin, gain, want):
    config = build_job_config(hv7_request(hv7_lfe_gain_mode=gain), is_admin=is_admin)
    assert config["hv7_lfe_gain_mode"] == want
    assert config["hv7_audio_upload_id"] == SECONDARY_ID
    assert "hv7_audio_profile" not in config
    assert "video_id" not in config


@pytest.mark.parametrize("profile", ["classic", "lsb_dct", "dct_qim_ecc"])
def test_hv7_accepts_hv2_protection_and_variations(profile):
    config = build_job_config(hv7_request(
        hv2_robustness=profile, hv2_variation_mode="manual",
        hv2_variation_template_ids=["warm_crop", "cool_cinematic"],
        lsb_intensity=0.4, face_attack=True, visual_noise_enabled=True,
    ))
    assert config["hide_mode"] == "hide_video_7"
    assert config["hv2_robustness"] == profile
    assert config["hv2_variation_template_ids"] == ["warm_crop", "cool_cinematic"]
    assert isinstance(config["_hv2_variation_seed"], int)
    assert config["lsb_intensity"] == 0.4
    assert config["face_attack"] is True
    assert config["visual_noise_enabled"] is True
    if profile != "classic":
        assert config["hv2_signature_profile"]["name"] == profile


@pytest.mark.parametrize("fields", [
    {"hv2_variation_mode": "automatic", "hv2_variation_count": 6},
    {"hv2_variation_mode": "manual", "hv2_variation_template_ids": ["unknown"]},
    {"hv2_variation_mode": "manual", "hv2_variation_template_ids": ["warm_crop", "warm_crop"]},
])
def test_hv7_keeps_hv2_variation_limits(fields):
    with pytest.raises(ValidationError):
        hv7_request(**fields)


def audio_record(**fields):
    return {
        "upload_id": SECONDARY_ID, "owner_id": "owner-1", "state": "available",
        "kind": "audio", "filename": "overlay.MP3", "path": "/private/audio.mp3",
        "video_info": {"duration_sec": 4, "channels": 2, "sample_rate": 44100,
                       "codec": "mp3", "audio_streams": 1}, **fields,
    }


@pytest.fixture
def processing_context():
    user = User(id="owner-1", username="owner", password_hash="hash",
                allowed_modules=["hide_video_7"])
    video = {"owner_id": user.id, "kind": "video", "path": "/private/video.mp4",
             "filename": "video.mp4", "video_info": {"has_audio": False}}
    decision = {"requested_route": "auto", "selected_route": "cloud",
                "policy_version": "test", "reasons": []}
    with (
        patch.object(routes_process, "USE_DISTRIBUTED_WORKERS", True),
        patch.object(routes_process, "is_desktop_runtime", return_value=False),
        patch.object(routes_process, "resolve_execution_route", return_value=decision),
        patch.object(routes_process.file_store, "get_file") as get_file,
        patch.object(routes_process.file_store, "publish_shared") as publish,
        patch.object(routes_process.job_manager, "create_job") as create,
        patch.object(routes_process, "dispatch_cloud_job") as dispatch,
    ):
        create.return_value = SimpleNamespace(job_id="job-1", status=JobStatus.PENDING)
        dispatch.return_value = SimpleNamespace(request_id="request-1")
        yield user, video, get_file, publish, create, dispatch


def test_hv7_queues_silent_video_and_publishes_owned_mp3(processing_context):
    user, video, get_file, publish, create, dispatch = processing_context
    get_file.side_effect = [video, audio_record()]
    result = asyncio.run(start_processing(hv7_request(hv7_lfe_gain_mode="original"), user))
    assert result["job_id"] == "job-1"
    publish.assert_called_once_with(SECONDARY_ID)
    dispatch.assert_called_once_with(
        "job-1", "hide_video_7", file_size_bytes=None
    )
    config = create.call_args.args[1]
    assert config["hv7_lfe_gain_mode"] == "attenuated"
    assert config["hv7_audio_upload_id"] == SECONDARY_ID
    assert "/private" not in str(result)
    assert "/private" not in str(config)


@pytest.mark.parametrize("record,status_code", [
    (None, 404), (audio_record(owner_id="someone-else"), 404),
    (audio_record(state="missing"), 400), (audio_record(state="deleted"), 400),
    (audio_record(kind="video"), 400), (audio_record(filename="overlay.wav"), 400),
    (audio_record(video_info={}), 400),
] + [(audio_record(video_info={
    "codec": "mp3", "audio_streams": 1, "duration_sec": 4,
    "channels": 2, "sample_rate": 44100, **invalid,
}), 400) for invalid in [
    {"codec": "aac"}, {"duration_sec": 0}, {"duration_sec": float("nan")},
    {"channels": 0}, {"sample_rate": 0}, {"audio_streams": 0},
]])
def test_hv7_rejects_invalid_secondary_before_queueing(processing_context, record, status_code):
    user, video, get_file, publish, create, _ = processing_context
    get_file.side_effect = [video, record]
    with pytest.raises(HTTPException) as raised:
        asyncio.run(start_processing(hv7_request(), user))
    assert raised.value.status_code == status_code
    create.assert_not_called()
    publish.assert_not_called()


def test_hv7_admin_cannot_use_another_owners_secondary_upload(processing_context):
    user, video, get_file, publish, create, _ = processing_context
    user.role = "admin"
    get_file.side_effect = [video, audio_record(owner_id="someone-else")]
    with pytest.raises(HTTPException) as raised:
        asyncio.run(start_processing(hv7_request(), user))
    assert raised.value.status_code == 404
    create.assert_not_called()


@pytest.mark.parametrize("kind", ["audio", "image"])
def test_hv7_requires_a_primary_video(processing_context, kind):
    user, video, get_file, publish, create, _ = processing_context
    get_file.return_value = {**video, "kind": kind}
    with pytest.raises(HTTPException) as raised:
        asyncio.run(start_processing(hv7_request(), user))
    assert raised.value.status_code == 400
    create.assert_not_called()
