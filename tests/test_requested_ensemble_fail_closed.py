from types import SimpleNamespace

import numpy as np
import pytest
import torch

from backend.attacks.ensemble_gradient import compute_ensemble_gradient
from backend.models import face_wrapper, ensemble_registry
from backend.models.errors import ModelCapabilityUnavailable
from backend.models.local_loading import artifact_only_video_pipeline


@pytest.mark.parametrize("failed_model", ["cosface", "adaface"])
def test_face_gradient_propagates_corrupt_requested_ensemble_weights(monkeypatch, tmp_path, failed_model):
    artifact = tmp_path / "face" / ("cosface_r34.pt" if failed_model == "cosface" else "adaface_mbv3.pt")
    artifact.parent.mkdir()
    artifact.write_bytes(b"corrupt trained artifact")
    monkeypatch.setattr(face_wrapper, "MODELS_DIR", tmp_path)
    monkeypatch.setattr(face_wrapper, "get_device", lambda: torch.device("cpu"))
    monkeypatch.setattr(face_wrapper, "get_face_model", lambda: lambda value: value.mean(dim=(2, 3)))
    for name in ("cosface", "adaface"):
        if name == failed_model:
            monkeypatch.setattr(face_wrapper, "_" + name + "_model", None)
            constructor = "CosFaceModel" if name == "cosface" else "AdaFaceModel"
            monkeypatch.setattr(face_wrapper, constructor, lambda: torch.nn.Linear(1, 1))
        else:
            monkeypatch.setattr(face_wrapper, "get_" + name + "_model", lambda: lambda value: value.mean(dim=(2, 3)))
    with pytest.raises(ModelCapabilityUnavailable) as raised:
        face_wrapper.compute_face_gradient_for_frame(
            torch.zeros(1, 3, 8, 8), [np.zeros((8, 8, 3), dtype=np.uint8)],
            None, torch.device("cpu"), cached_boxes=[[(0, 0, 8, 8)]],
            face_ensemble=True, original_ensemble_embs=[torch.ones(1, 3)] * 3,
        )
    assert raised.value.capabilities == ("face_ensemble_processor",)


def test_consuming_ensemble_gradient_propagates_corrupt_local_checkpoint(monkeypatch, tmp_path):
    checkpoint = tmp_path / "torch/hub/checkpoints/resnet50-11ad3fa6.pth"
    checkpoint.parent.mkdir(parents=True)
    checkpoint.write_bytes(b"corrupt checkpoint")
    monkeypatch.setenv("ADVERSARIAL_VIDEO_MODEL_DIR", str(tmp_path))
    monkeypatch.setattr(ensemble_registry, "_ensemble_cache", {})
    monkeypatch.setattr(ensemble_registry, "get_device", lambda: torch.device("cpu"))

    @artifact_only_video_pipeline
    def attack(job):
        return compute_ensemble_gradient(torch.zeros(1, 3, 8, 8), ["resnet50"], torch.device("cpu"))

    with pytest.raises(ModelCapabilityUnavailable) as raised:
        attack(SimpleNamespace(config={"hide_mode": "hide_video_7"}))
    assert raised.value.capabilities == ("vision_ensemble_processor",)
