from types import SimpleNamespace

from backend.models import optional_validation
from backend.models.capability_catalog import CapabilityStatus


def _status(state, reason=""):
    return CapabilityStatus(
        capability_id="face_validator",
        role="validator",
        provider="onnxruntime",
        model_id="insightface/antelopev2",
        state=state,
        reason=reason,
    )


def test_validator_root_can_be_bundled_outside_a_mounted_model_volume(monkeypatch, tmp_path):
    bundled = tmp_path / "bundled"
    monkeypatch.setenv("HIDEVIDEO_FACE_VALIDATOR_ROOT", str(bundled))

    assert optional_validation._default_model_root() == bundled


def test_optional_validation_is_explicit_when_not_requested(tmp_path):
    result = optional_validation.run_optional_model_validation(
        {"hide_mode": "hide_video_2", "face_attack": False},
        tmp_path / "source.mp4",
        tmp_path / "output.mp4",
        model_root=tmp_path,
    )

    assert result["face_validator"] == {
        "status": "skipped",
        "reason": "not_requested",
        "model_id": "insightface/antelopev2",
    }


def test_independent_admin_validation_runs_without_enabling_face_attack(monkeypatch, tmp_path):
    monkeypatch.setattr(optional_validation, "inspect_local_capabilities", lambda *_: {
        "face_validator": _status("ready"),
    })

    result = optional_validation.run_optional_model_validation(
        {"hide_mode": "hide_video_2", "face_attack": False, "face_validation": True},
        tmp_path / "source.mp4",
        tmp_path / "output.mp4",
        model_root=tmp_path,
        validate_face=lambda *_args, **_kwargs: {"comparison_outcome": "measured"},
    )

    assert result["face_validator"]["status"] == "completed"
    assert result["face_validator"]["comparison_outcome"] == "measured"


def test_missing_optional_validator_is_reported_but_does_not_raise(monkeypatch, tmp_path):
    monkeypatch.setattr(optional_validation, "inspect_local_capabilities", lambda *_: {
        "face_validator": _status("missing", "artifact_missing"),
    })

    result = optional_validation.run_optional_model_validation(
        {"hide_mode": "hide_video_7", "face_attack": True},
        tmp_path / "source.mp4",
        tmp_path / "output.mp4",
        model_root=tmp_path,
    )

    assert result["face_validator"]["status"] == "skipped"
    assert result["face_validator"]["reason"] == "artifact_missing"


def test_validator_failure_is_explicit_and_non_blocking(monkeypatch, tmp_path):
    monkeypatch.setattr(optional_validation, "inspect_local_capabilities", lambda *_: {
        "face_validator": _status("ready"),
    })

    def fail(*_args, **_kwargs):
        raise RuntimeError("private path must not escape")

    result = optional_validation.run_optional_model_validation(
        {"hide_mode": "hide_video_2", "face_attack": True},
        tmp_path / "source.mp4",
        tmp_path / "output.mp4",
        model_root=tmp_path,
        validate_face=fail,
    )

    assert result["face_validator"] == {
        "status": "failed",
        "reason": "inference_failed",
        "model_id": "insightface/antelopev2",
        "error_type": "RuntimeError",
    }
    assert "private path" not in str(result)


def test_empty_frame_sample_is_reported_with_specific_reason(monkeypatch, tmp_path):
    monkeypatch.setattr(optional_validation, "inspect_local_capabilities", lambda *_: {
        "face_validator": _status("ready"),
    })

    def fail(*_args, **_kwargs):
        raise ValueError("face_validator_no_sampled_frames")

    result = optional_validation.run_optional_model_validation(
        {"hide_mode": "hide_video_2", "face_validation": True},
        tmp_path / "source.mp4",
        tmp_path / "output.mp4",
        model_root=tmp_path,
        validate_face=fail,
    )

    assert result["face_validator"] == {
        "status": "failed",
        "reason": "no_sampled_frames",
        "model_id": "insightface/antelopev2",
        "error_type": "ValueError",
    }


def test_ready_validator_returns_metrics(monkeypatch, tmp_path):
    monkeypatch.setattr(optional_validation, "inspect_local_capabilities", lambda *_: {
        "face_validator": _status("ready"),
    })
    metrics = {
        "comparison_outcome": "measured",
        "sampled_frames": 4,
        "comparable_faces": 3,
        "mean_cosine_similarity": 0.42,
    }

    result = optional_validation.run_optional_model_validation(
        {"hide_mode": "hide_video_2", "face_attack": True},
        tmp_path / "source.mp4",
        tmp_path / "output.mp4",
        model_root=tmp_path,
        validate_face=lambda *_args, **_kwargs: metrics,
    )

    assert result["face_validator"] == {
        "status": "completed",
        "reason": "",
        "model_id": "insightface/antelopev2",
        **metrics,
    }


def test_attach_validation_keeps_video_result_when_validator_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(optional_validation, "run_optional_model_validation", lambda *_args, **_kwargs: {
        "face_validator": {"status": "failed", "reason": "inference_failed"},
    })
    result = {"output_video": str(tmp_path / "out.mp4"), "hide_mode": "hide_video_2"}

    attached = optional_validation.attach_optional_model_validation(
        result,
        config={"face_attack": True},
        source_path=tmp_path / "in.mp4",
    )

    assert attached["output_video"] == result["output_video"]
    assert attached["model_validation"]["face_validator"]["status"] == "failed"
