from pathlib import Path

import numpy as np
import pytest

from backend.video_variations import hv2_reprotect
from backend.video_variations import pipeline as variation_pipeline


@pytest.mark.parametrize("mode", ["cloak", "embed"])
def test_reapply_hv2_reuses_selected_lsb_parameters(monkeypatch, tmp_path, mode):
    observed = {}
    persisted_seed = 2**60 + 123

    class Attack:
        def __init__(self, **kwargs):
            observed.update(kwargs)

        def perturb_frames(self, frames):
            observed["calls"] = observed.get("calls", 0) + 1
            return [frames[0] + 1]

    def reconstruct(**kwargs):
        frame = np.zeros((8, 8, 3), dtype=np.uint8)
        intended = kwargs["apply_fn"](frame)
        Path(kwargs["output_path"]).write_bytes(b"mp4")
        return kwargs["output_path"], [intended], [0]

    monkeypatch.setattr(hv2_reprotect, "LSBAttack", Attack)
    monkeypatch.setattr(hv2_reprotect, "get_video_info", lambda _path: {"fps": 30.0})
    monkeypatch.setattr(hv2_reprotect, "reconstruct_hv2_streaming", reconstruct)

    result = hv2_reprotect.reapply_hv2(
        tmp_path / "edited.mp4", tmp_path / "final.mp4",
        {"lsb_mode": mode, "lsb_intensity": 0.37, "lsb_affect_bits": 3,
         "metadata_clean": False, "hv2_robustness": "classic",
         "_hv2_variation_seed": persisted_seed},
    )

    assert observed["mode"] == mode
    assert observed["intensity"] == 0.37
    assert observed["affect_bits"] == 3
    assert observed["seed"] == persisted_seed % 2**32
    assert observed["calls"] == 1
    assert result["sample_indices"] == [0]


def test_robust_reapplication_orders_lsb_before_signature(monkeypatch, tmp_path):
    events = []

    class Attack:
        def __init__(self, **_kwargs):
            pass

        def perturb_frames(self, frames):
            events.append("lsb")
            return frames

    class Signature:
        def __init__(self, profile):
            assert profile == "lsb_dct"

        def __call__(self, frame):
            events.append("signature")
            return frame

    def reconstruct(**kwargs):
        kwargs["apply_fn"](np.zeros((8, 8, 3), dtype=np.uint8))
        Path(kwargs["output_path"]).write_bytes(b"mp4")
        return kwargs["output_path"], [], []

    monkeypatch.setattr(hv2_reprotect, "LSBAttack", Attack)
    monkeypatch.setattr(hv2_reprotect, "SignatureTransform", Signature)
    monkeypatch.setattr(hv2_reprotect, "get_video_info", lambda _path: {"fps": 24.0})
    monkeypatch.setattr(hv2_reprotect, "reconstruct_hv2_streaming", reconstruct)

    hv2_reprotect.reapply_hv2(
        tmp_path / "edited.mp4", tmp_path / "final.mp4",
        {"hv2_robustness": "lsb_dct", "metadata_clean": False},
    )
    assert events == ["lsb", "signature"]


def test_variation_metadata_forwards_seed_location_and_only_records_success(monkeypatch, tmp_path):
    monkeypatch.setattr(hv2_reprotect, "get_video_info", lambda _path: {"fps": 24.0})
    monkeypatch.setattr(
        hv2_reprotect,
        "reconstruct_hv2_streaming",
        lambda **kwargs: (
            Path(kwargs["output_path"]).write_bytes(b"mp4") or kwargs["output_path"],
            [],
            [],
        ),
    )
    observed = {}

    def metadata(source, destination, **kwargs):
        observed.update(source=source, destination=destination, **kwargs)
        return {"success": False, "mode": kwargs["mode"]}

    monkeypatch.setattr(hv2_reprotect, "process_metadata", metadata)
    result = hv2_reprotect.reapply_hv2(
        tmp_path / "edited.mp4", tmp_path / "final.mp4",
        {
            "metadata_clean": True,
            "metadata_mode": "simulate_mobile",
            "metadata_seed": 41,
            "metadata_include_location": True,
            "hv2_robustness": "classic",
        },
    )

    assert observed["seed"] == 41
    assert observed["include_location"] is True
    assert result["metadata"]["success"] is False
    assert "metadata" in result["module_execution"]["requested"]
    assert "metadata" not in result["module_execution"]["executed"]


@pytest.mark.parametrize(("effect", "status"), [
    ("verified", "verified"),
    ("retained", "verified"),
    ("degraded", "degraded"),
    ("not_detected", "not_detected"),
    ("not_retained", "not_detected"),
    ("not_available", "not_available"),
    ("not_measured", "not_available"),
])
def test_validation_status_is_normalized(monkeypatch, tmp_path, effect, status):
    monkeypatch.setattr(
        variation_pipeline,
        "validate_hv2_delivery",
        lambda **_kwargs: {"effect_status": effect, "measurement": 0.4},
    )
    result = variation_pipeline.validate_variation(
        tmp_path / "edited.mp4", tmp_path / "final.mp4",
        {"sample_indices": [], "intended_samples": []}, {"lsb_affect_bits": 1},
    )
    assert result["status"] == status
    assert result["admin_diagnostics"]["measurement"] == 0.4
