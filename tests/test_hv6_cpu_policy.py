import json
from pathlib import Path

import numpy as np

from backend.attacks.hv6_attack import create_hv6_attack
from backend.core.execution_policy import POLICY_VERSION, recommend_route


def test_hv6_local_route_needs_no_accelerator_vram_or_models():
    report = {
        "client_type": "desktop",
        "memory_class_gib": 8,
        "disk_class_gib": 8,
        "ffmpeg": True,
        "accelerator": "none",
        "vram_class_gib": 0,
        "models": [],
    }

    decision = recommend_route("hide_video_6", report, requested="local")

    assert POLICY_VERSION >= 2
    assert decision["selected_route"] == "local"
    assert decision["local_supported"] is True


def test_hv6_attack_reports_cpu_and_uses_no_model_attack():
    attack = create_hv6_attack({"hv6_strategy": "full_frame"})
    frame = np.zeros((8, 8, 3), dtype=np.uint8)

    output = attack.perturb_frame(frame)
    diagnostics = attack.diagnostics()

    assert output.shape == frame.shape
    assert output.dtype == frame.dtype
    assert diagnostics["device"] == "cpu"
    assert diagnostics["engine"] == "opencv_numpy"
    assert attack.combined_attack.__class__.__name__ == "CPUVisualTransform"


def test_hv6_has_no_required_model_artifacts():
    root = Path(__file__).resolve().parents[1]
    manifest = json.loads((root / "packaging" / "model_manifest.json").read_text())

    assert all(
        "hide_video_6" not in model.get("modules", [])
        for model in manifest["models"]
    )
