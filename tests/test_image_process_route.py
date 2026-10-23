import asyncio
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from backend.api import routes_process
from backend.api.routes_process import ProcessRequest, build_job_config
from backend.auth.models import User


@pytest.mark.parametrize("profile", ["fast", "strong"])
def test_process_request_accepts_public_image_profiles(profile):
    request = ProcessRequest(
        video_id="image-1",
        hide_mode="hide_image_1",
        image_profile=profile,
    )

    assert request.image_profile == profile


def test_process_request_rejects_unknown_image_profile():
    with pytest.raises(ValidationError):
        ProcessRequest(
            video_id="image-1",
            hide_mode="hide_image_1",
            image_profile="preview",
        )


@pytest.mark.parametrize(
    ("mode", "profile", "expected"),
    [
        (
            "hide_image_1",
            "fast",
            {
                "method": "fgsm",
                "quality": "fast",
                "steps": 1,
                "eps": 4 / 255,
                "alpha": 1 / 255,
                "target_model": "both",
                "lambda_yolo": 0.5,
                "lambda_clip": 0.5,
                "face_attack": False,
                "ocr_attack": False,
                "nsfw_attack": False,
                "hash_attack": False,
            },
        ),
        (
            "hide_image_2",
            "strong",
            {
                "method": "pgd",
                "quality": "high",
                "steps": 20,
                "eps": 8 / 255,
                "alpha": 1 / 255,
                "target_model": "both",
                "lambda_yolo": 0.0,
                "lambda_clip": 0.0,
                "face_attack": True,
                "ocr_attack": True,
                "nsfw_attack": True,
                "hash_attack": True,
            },
        ),
    ],
)
def test_non_admin_image_config_uses_server_owned_profile(mode, profile, expected):
    request = ProcessRequest(
        video_id="image-1",
        hide_mode=mode,
        image_profile=profile,
        method="fgsm" if expected["method"] == "pgd" else "pgd",
        quality="preview",
        target_model="clip",
        lambda_yolo=0.9,
        lambda_clip=0.1,
        eps=0,
        lambda_face=0,
        face_feature_weight=0,
        lambda_ocr=0,
        ocr_feature_weight=0,
        lambda_nsfw=0,
        nsfw_feature_weight=0,
        lambda_hash=0,
        face_attack=not expected["face_attack"],
        ocr_attack=not expected["ocr_attack"],
        nsfw_attack=not expected["nsfw_attack"],
        hash_attack=not expected["hash_attack"],
    )

    config = build_job_config(request, is_admin=False)

    assert config["image_profile"] == profile
    assert config["metadata_clean"] is False
    for key, value in expected.items():
        assert config[key] == value


def test_admin_image_config_preserves_technical_values():
    request = ProcessRequest(
        video_id="image-1",
        hide_mode="hide_image_2",
        image_profile="fast",
        method="pgd",
        quality="preview",
        target_model="clip",
        lambda_yolo=0.7,
        lambda_clip=0.2,
        face_attack=False,
        ocr_attack=False,
        nsfw_attack=False,
        hash_attack=False,
    )

    config = build_job_config(request, is_admin=True)

    assert config["method"] == "pgd"
    assert config["quality"] == "preview"
    assert config["target_model"] == "clip"
    assert config["lambda_yolo"] == 0.7
    assert config["lambda_clip"] == 0.2
    assert config["face_attack"] is False
    assert config["ocr_attack"] is False
    assert config["nsfw_attack"] is False
    assert config["hash_attack"] is False


def test_non_admin_image_profile_cannot_zero_server_owned_attack_weights():
    config = build_job_config(ProcessRequest(
        video_id="image-1",
        hide_mode="hide_image_2",
        image_profile="strong",
        eps=0,
        lambda_face=0,
        face_feature_weight=0,
        lambda_ocr=0,
        ocr_feature_weight=0,
        lambda_nsfw=0,
        nsfw_feature_weight=0,
        lambda_hash=0,
    ), is_admin=False)

    assert config["eps"] == 8 / 255
    assert config["lambda_face"] > 0
    assert config["face_feature_weight"] > 0
    assert config["lambda_ocr"] > 0
    assert config["ocr_feature_weight"] > 0
    assert config["lambda_nsfw"] > 0
    assert config["nsfw_feature_weight"] > 0
    assert config["lambda_hash"] > 0


def test_non_admin_image_profile_resets_hidden_targeting_and_face_options():
    config = build_job_config(ProcessRequest(
        video_id="image-1",
        hide_mode="hide_image_2",
        image_profile="strong",
        yolo_mode="misclassify",
        yolo_target_class=999,
        clip_target_text="forged target",
        clip_original_text="forged original",
        face_mode="impersonate",
        face_reference_id="forged-reference",
        face_ensemble=True,
        face_freq_attack=True,
        face_makeup_attack=True,
    ), is_admin=False)

    assert config["yolo_mode"] == "suppress"
    assert config["yolo_target_class"] is None
    assert config["clip_target_text"] == "an empty room"
    assert config["clip_original_text"] is None
    assert config["face_mode"] == "disrupt"
    assert config["face_reference_id"] is None
    assert config["face_ensemble"] is False
    assert config["face_freq_attack"] is False
    assert config["face_makeup_attack"] is False


def test_admin_image_ensemble_requires_its_processor_capability():
    config = build_job_config(ProcessRequest(
        video_id="image-1",
        hide_mode="hide_image_2",
        face_attack=True,
        face_ensemble=True,
    ), is_admin=True)

    assert config["_required_model_capabilities"] == [
        "face_processor",
        "ocr_processor",
        "content_classifier_processor",
        "face_ensemble_processor",
    ]


@pytest.mark.parametrize(
    ("mode", "required"),
    [
        ("hide_image_1", ["yolo_classifier", "clip_classifier"]),
        (
            "hide_image_2",
            ["face_processor", "ocr_processor", "content_classifier_processor"],
        ),
    ],
)
def test_image_config_persists_required_model_capabilities(mode, required):
    config = build_job_config(
        ProcessRequest(video_id="image-1", hide_mode=mode),
        is_admin=True,
    )

    assert config["_required_model_capabilities"] == required


@pytest.mark.parametrize(
    ("mode", "required"),
    [
        ("hide_image_1", ["yolo_classifier", "clip_classifier"]),
        (
            "hide_image_2",
            ["face_processor", "ocr_processor", "content_classifier_processor"],
        ),
    ],
)
def test_image_route_rejects_missing_capabilities_before_job_creation(
    monkeypatch, tmp_path, mode, required,
):
    user = User(
        id="owner-1",
        username="owner",
        password_hash="hash",
        role="user",
        allowed_modules=[mode],
    )
    monkeypatch.setattr(routes_process, "USE_DISTRIBUTED_WORKERS", False)
    monkeypatch.setattr(routes_process, "is_desktop_runtime", lambda: True)
    monkeypatch.setattr(
        routes_process,
        "resolve_execution_route",
        lambda *_args: {
            "policy_version": 2,
            "requested_route": "auto",
            "selected_route": "local",
            "local_supported": True,
            "reasons": ["test"],
        },
    )
    monkeypatch.setenv("ADVERSARIAL_VIDEO_MODEL_DIR", str(tmp_path))
    monkeypatch.setattr(routes_process.file_store, "get_file", lambda _: {
        "path": str(tmp_path / "input.png"),
        "owner_id": user.id,
        "kind": "image",
        "filename": "input.png",
    })
    create_job = Mock(side_effect=AssertionError("preflight must run before job creation"))
    dispatch = Mock(side_effect=AssertionError("self-hosted processing must not dispatch"))
    monkeypatch.setattr(routes_process.job_manager, "create_job", create_job)
    monkeypatch.setattr(routes_process, "dispatch_cloud_job", dispatch)

    with pytest.raises(HTTPException) as raised:
        asyncio.run(routes_process.start_processing(
            ProcessRequest(video_id="image-1", hide_mode=mode),
            user,
        ))

    assert raised.value.status_code == 409
    assert raised.value.detail == {
        "message": "A proteção selecionada ainda não está disponível neste ambiente.",
    }
    assert not any(capability in str(raised.value.detail) for capability in required)
    create_job.assert_not_called()
    dispatch.assert_not_called()


def test_distributed_image_preflight_uses_model_repository(monkeypatch):
    from backend.models import artifact_repository
    from backend.persistence import database

    user = User(
        id="owner-1",
        username="owner",
        password_hash="hash",
        role="admin",
    )
    database_handle = object()
    model_repository = object()
    observed = {}
    job = Mock(
        job_id="job-1",
        status=Mock(value="pending"),
        config={},
        idempotency_reused=True,
    )
    monkeypatch.setattr(routes_process, "USE_DISTRIBUTED_WORKERS", True)
    monkeypatch.setattr(routes_process, "is_desktop_runtime", lambda: False)
    monkeypatch.setattr(
        routes_process,
        "resolve_execution_route",
        lambda *_args: {
            "policy_version": 2,
            "requested_route": "auto",
            "selected_route": "cloud",
            "local_supported": False,
            "reasons": ["test"],
        },
    )
    monkeypatch.setattr(routes_process.file_store, "get_file", lambda _: {
        "path": "/missing/input.png",
        "owner_id": user.id,
        "kind": "image",
        "filename": "input.png",
    })
    monkeypatch.setattr(database, "get_database", lambda: database_handle)
    monkeypatch.setattr(
        artifact_repository,
        "PostgresModelRepository",
        lambda received: model_repository if received is database_handle else None,
    )

    def preflight(config, *, distributed, repository, model_root):
        observed.update(
            config=config,
            distributed=distributed,
            repository=repository,
            model_root=model_root,
        )

    monkeypatch.setattr(routes_process, "preflight_process_capabilities", preflight)
    monkeypatch.setattr(routes_process.job_manager, "create_job", lambda *_args, **_kwargs: job)

    asyncio.run(routes_process.start_processing(
        ProcessRequest(video_id="image-1", hide_mode="hide_image_1"),
        user,
    ))

    assert observed["distributed"] is True
    assert observed["repository"] is model_repository
    assert observed["model_root"] is None
    assert observed["config"]["_required_model_capabilities"] == [
        "yolo_classifier",
        "clip_classifier",
    ]


def test_self_hosted_image_request_never_dispatches_to_cloud(monkeypatch):
    user = User(
        id="owner-1",
        username="owner",
        password_hash="hash",
        role="admin",
    )
    dispatch = Mock(side_effect=AssertionError("self-hosted processing must not dispatch"))
    create_job = Mock(side_effect=AssertionError("rejected routing must not create a job"))
    monkeypatch.setattr(routes_process, "USE_DISTRIBUTED_WORKERS", False)
    monkeypatch.setattr(routes_process, "is_desktop_runtime", lambda: True)
    monkeypatch.setattr(
        routes_process,
        "resolve_execution_route",
        lambda *_args: {
            "policy_version": 2,
            "requested_route": "cloud",
            "selected_route": "cloud",
            "local_supported": True,
            "reasons": ["test"],
        },
    )
    monkeypatch.setattr(routes_process, "dispatch_cloud_job", dispatch)
    monkeypatch.setattr(routes_process.job_manager, "create_job", create_job)

    with pytest.raises(HTTPException) as raised:
        asyncio.run(routes_process.start_processing(
            ProcessRequest(
                video_id="image-1",
                hide_mode="hide_image_1",
                execution_route="cloud",
            ),
            user,
        ))

    assert raised.value.status_code == 409
    create_job.assert_not_called()
    dispatch.assert_not_called()
