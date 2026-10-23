import pytest

from backend.models.capability_catalog import required_processor_capabilities
from backend.pipeline.orchestrator import (
    apply_public_image_profile,
    build_image_attack_config,
)


@pytest.mark.parametrize(
    ("profile", "method", "quality", "steps"),
    [
        ("fast", "fgsm", "fast", 1),
        ("strong", "pgd", "high", 20),
    ],
)
def test_public_image_profiles_override_forged_technical_values(
    profile, method, quality, steps,
):
    original = {
        "hide_mode": "hide_image_1",
        "image_profile": profile,
        "method": "pgd" if method == "fgsm" else "fgsm",
        "quality": "preview",
        "steps": 99,
        "target_model": "clip",
        "lambda_yolo": 0,
        "lambda_clip": 0,
    }

    resolved = apply_public_image_profile(original)

    assert resolved["method"] == method
    assert resolved["quality"] == quality
    assert resolved["steps"] == steps
    assert resolved["target_model"] == "both"
    assert resolved["lambda_yolo"] == 0.5
    assert resolved["lambda_clip"] == 0.5
    assert original["quality"] == "preview"


def test_public_image_two_profile_owns_every_required_processor_flag():
    resolved = apply_public_image_profile({
        "hide_mode": "hide_image_2",
        "image_profile": "fast",
        "face_attack": False,
        "ocr_attack": False,
        "nsfw_attack": False,
        "hash_attack": False,
    })

    assert resolved["method"] == "fgsm"
    assert resolved["steps"] == 1
    assert resolved["lambda_yolo"] == 0.0
    assert resolved["lambda_clip"] == 0.0
    assert resolved["face_attack"] is True
    assert resolved["ocr_attack"] is True
    assert resolved["nsfw_attack"] is True
    assert resolved["hash_attack"] is True


def test_public_image_profile_rejects_unknown_profile_and_non_image_mode():
    with pytest.raises(ValueError, match="image profile"):
        apply_public_image_profile({
            "hide_mode": "hide_image_1", "image_profile": "preview",
        })
    with pytest.raises(ValueError, match="image mode"):
        apply_public_image_profile({
            "hide_mode": "hide_video_2", "image_profile": "strong",
        })


@pytest.mark.parametrize(
    ("mode", "required"),
    [
        ("hide_image_1", ("yolo_classifier", "clip_classifier")),
        (
            "hide_image_2",
            ("face_processor", "ocr_processor", "content_classifier_processor"),
        ),
    ],
)
def test_image_modes_declare_all_processors_the_pipeline_will_use(mode, required):
    assert required_processor_capabilities({"hide_mode": mode}) == required


def test_image_attack_config_consumes_resolved_public_profile_exactly():
    resolved = apply_public_image_profile({
        "hide_mode": "hide_image_1", "image_profile": "strong",
    })

    attack = build_image_attack_config(resolved)

    assert attack["method"] == "pgd"
    assert attack["steps"] == 20
    assert attack["lambda_yolo"] == 0.5
    assert attack["lambda_clip"] == 0.5

