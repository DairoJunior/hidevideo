"""HV2/HV7 must reject absent legacy artifacts before download-capable calls."""

import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import ModuleType, SimpleNamespace

import numpy as np
import pytest
import torch

from backend.models import ensemble_registry, model_cache
from backend.models.errors import ModelCapabilityUnavailable
from backend.pipeline import orchestrator


class DownloadAttempt(Exception):
    pass


@pytest.fixture(autouse=True)
def stub_hv7_media_normalization(monkeypatch):
    """Keep artifact-loader tests independent from real media preparation."""
    monkeypatch.setattr(
        orchestrator,
        "normalize_hv7_visual_audio",
        lambda *_args, **_kwargs: None,
    )


@pytest.fixture
def models(monkeypatch, tmp_path):
    monkeypatch.setenv("ADVERSARIAL_VIDEO_MODEL_DIR", str(tmp_path))
    monkeypatch.delenv("MODEL_OFFLINE_REQUIRED", raising=False)
    monkeypatch.setattr(model_cache, "_yolo_model", None)
    monkeypatch.setattr(model_cache, "_clip_model", None)
    monkeypatch.setattr(model_cache, "_clip_preprocess", None)
    monkeypatch.setattr(ensemble_registry, "_ensemble_cache", {})
    monkeypatch.setattr(model_cache, "get_device", lambda: torch.device("cpu"))
    monkeypatch.setattr(ensemble_registry, "get_device", lambda: torch.device("cpu"))
    calls = []

    def download(*args, **kwargs):
        calls.append((args, kwargs))
        raise DownloadAttempt

    clip = ModuleType("clip")
    clip.load = download
    yolo = ModuleType("ultralytics")
    yolo.YOLO = download
    monkeypatch.setitem(sys.modules, "clip", clip)
    monkeypatch.setitem(sys.modules, "ultralytics", yolo)
    return SimpleNamespace(root=tmp_path, calls=calls, clip=clip, yolo=yolo)


def run_scoped(monkeypatch, module, action):
    monkeypatch.setattr(orchestrator, "_run_hv2_streaming_pipeline", lambda **_: action())
    monkeypatch.setattr(orchestrator, "_complete_hv2_job", lambda _job, result, *_: result)
    monkeypatch.setattr(orchestrator, "complete_hv7_job", lambda _job, result, *_: result)
    return orchestrator.run_pipeline(
        SimpleNamespace(config={"hide_mode": module}), "unused.mp4",
        manage_job_lifecycle=False,
    )


@pytest.mark.parametrize("module", ["hide_video_2", "hide_video_7"])
@pytest.mark.parametrize("load", ["yolo", "clip", "ensemble_yolo", "ensemble_clip"])
def test_hv2_hv7_missing_legacy_artifacts_fail_before_download(monkeypatch, models, module, load):
    loaders = {
        "yolo": model_cache.get_yolo_model,
        "clip": model_cache.get_clip_model,
        "ensemble_yolo": lambda: ensemble_registry.load_ensemble_model("yolov8s"),
        "ensemble_clip": lambda: ensemble_registry.load_ensemble_model("RN50"),
    }
    with pytest.raises(ModelCapabilityUnavailable) as raised:
        run_scoped(monkeypatch, module, loaders[load])
    assert models.calls == []
    assert str(models.root) not in str(raised.value)
    assert len(str(raised.value)) < 160


@pytest.mark.parametrize("module", ["hide_video_2", "hide_video_7"])
def test_hv2_hv7_missing_torchvision_ensemble_fails_before_constructor(monkeypatch, models, module):
    torchvision = ModuleType("torchvision")
    backbones = ModuleType("torchvision.models")
    backbones.ResNet50_Weights = SimpleNamespace(DEFAULT=SimpleNamespace(url="https://example.test/resnet50-local.pth"))

    def construct(**kwargs):
        raise DownloadAttempt

    backbones.resnet50 = construct
    torchvision.models = backbones
    monkeypatch.setitem(sys.modules, "torchvision", torchvision)
    monkeypatch.setitem(sys.modules, "torchvision.models", backbones)
    with pytest.raises(ModelCapabilityUnavailable):
        run_scoped(monkeypatch, module, lambda: ensemble_registry.load_ensemble_model("resnet50"))


@pytest.mark.parametrize("layout", ["catalog", "legacy"])
@pytest.mark.parametrize("kind", ["yolo", "clip"])
def test_scoped_loaders_pass_local_paths_and_reuse_cache(monkeypatch, models, layout, kind):
    filename = "yolov8n.pt" if kind == "yolo" else "ViT-B-32.pt"
    path = models.root / (f"{kind}/{filename}" if layout == "catalog" else filename)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"verified fixture")
    loaded = SimpleNamespace(to=lambda *_: None, predict=lambda *_args, **_kwargs: [])
    calls = []

    def construct(value, **kwargs):
        assert Path(value) == path
        calls.append(value)
        return loaded if kind == "yolo" else (loaded, "preprocess")

    monkeypatch.setattr(models.yolo, "YOLO", construct)
    monkeypatch.setattr(models.clip, "load", construct)
    loader = model_cache.get_yolo_model if kind == "yolo" else model_cache.get_clip_model
    first = run_scoped(monkeypatch, "hide_video_2", loader)
    path.unlink()
    second = run_scoped(monkeypatch, "hide_video_7", loader)
    if kind == "yolo":
        assert second is first
    else:
        assert second[0] is first[0]
        assert second[1] is first[1]
    assert len(calls) == 1


def test_scoped_torchvision_loads_local_state_without_pretrained_fetch(monkeypatch, models):
    checkpoint = models.root / "torch/hub/checkpoints/resnet50-local.pth"
    checkpoint.parent.mkdir(parents=True)
    checkpoint.write_bytes(b"fixture")
    torchvision = ModuleType("torchvision")
    backbones = ModuleType("torchvision.models")
    backbones.ResNet50_Weights = SimpleNamespace(DEFAULT=SimpleNamespace(url="https://example.test/resnet50-local.pth"))
    loaded = torch.nn.Linear(1, 1)

    def construct(*, weights):
        assert weights is None
        return loaded

    def read(path, *, map_location, weights_only):
        assert Path(path) == checkpoint
        assert weights_only is True
        return {"weight": torch.tensor([[3.0]]), "bias": torch.tensor([4.0])}

    backbones.resnet50 = construct
    torchvision.models = backbones
    monkeypatch.setitem(sys.modules, "torchvision", torchvision)
    monkeypatch.setitem(sys.modules, "torchvision.models", backbones)
    monkeypatch.setattr(ensemble_registry.torch, "load", read)
    result = run_scoped(monkeypatch, "hide_video_2", lambda: ensemble_registry.load_ensemble_model("resnet50"))
    assert result is loaded
    assert loaded.weight.item() == 3.0
    assert loaded.bias.item() == 4.0
    assert loaded.training is False


@pytest.mark.parametrize("module", ["hide_video_2", "hide_video_7"])
def test_scoped_densenet_strictly_loads_legacy_checkpoint_keys(monkeypatch, models, module):
    import torchvision.models as backbones

    original_constructor = backbones.densenet121
    state = original_constructor(weights=None).state_dict()
    legacy_keys = {
        "features.denseblock1.denselayer1.norm1.weight": "features.denseblock1.denselayer1.norm.1.weight",
        "features.denseblock1.denselayer1.norm1.bias": "features.denseblock1.denselayer1.norm.1.bias",
        "features.denseblock1.denselayer1.norm1.running_mean": "features.denseblock1.denselayer1.norm.1.running_mean",
        "features.denseblock1.denselayer1.norm1.running_var": "features.denseblock1.denselayer1.norm.1.running_var",
        "features.denseblock1.denselayer1.conv1.weight": "features.denseblock1.denselayer1.conv.1.weight",
        "features.denseblock1.denselayer1.norm2.weight": "features.denseblock1.denselayer1.norm.2.weight",
        "features.denseblock1.denselayer1.norm2.bias": "features.denseblock1.denselayer1.norm.2.bias",
        "features.denseblock1.denselayer1.norm2.running_mean": "features.denseblock1.denselayer1.norm.2.running_mean",
        "features.denseblock1.denselayer1.norm2.running_var": "features.denseblock1.denselayer1.norm.2.running_var",
        "features.denseblock1.denselayer1.conv2.weight": "features.denseblock1.denselayer1.conv.2.weight",
    }
    for current, legacy in legacy_keys.items():
        state[legacy] = torch.full_like(state.pop(current), 0.125)
    checkpoint = models.root / "torch/hub/checkpoints/densenet121-a639ec97.pth"
    checkpoint.parent.mkdir(parents=True)
    torch.save(state, checkpoint)

    def construct(*, weights):
        assert weights is None
        return original_constructor(weights=None)

    def forbidden_download(*args, **kwargs):
        raise DownloadAttempt

    monkeypatch.setattr(backbones, "densenet121", construct)
    monkeypatch.setattr(torch.hub, "download_url_to_file", forbidden_download)
    loaded = run_scoped(monkeypatch, module, lambda: ensemble_registry.load_ensemble_model("densenet121"))
    loaded_state = loaded.state_dict()
    for current, legacy in legacy_keys.items():
        assert legacy not in loaded_state
        assert torch.all(loaded_state[current] == 0.125)
    assert loaded.training is False


def test_scoped_densenet_still_rejects_incomplete_legacy_state(monkeypatch, models):
    checkpoint = models.root / "torch/hub/checkpoints/densenet121-a639ec97.pth"
    checkpoint.parent.mkdir(parents=True)
    torch.save({
        "features.denseblock1.denselayer1.norm.1.weight": torch.ones(64),
    }, checkpoint)
    with pytest.raises(ModelCapabilityUnavailable) as raised:
        run_scoped(monkeypatch, "hide_video_2", lambda: ensemble_registry.load_ensemble_model("densenet121"))
    assert raised.value.capabilities == ("vision_ensemble_processor",)
    assert "densenet121" not in ensemble_registry._ensemble_cache


def test_no_download_scope_is_reset_after_failure(monkeypatch, models):
    with pytest.raises(ModelCapabilityUnavailable):
        run_scoped(monkeypatch, "hide_video_2", model_cache.get_clip_model)
    with pytest.raises(DownloadAttempt):
        model_cache.get_clip_model()
    assert len(models.calls) == 1


def test_classic_hv2_classification_rejects_missing_yolo(monkeypatch, models):
    frame = np.zeros((8, 8, 3), dtype=np.uint8)
    monkeypatch.setattr(orchestrator, "get_video_info", lambda _: {
        "width": 8, "height": 8, "total_frames": 1, "fps": 1,
    })
    monkeypatch.setattr(orchestrator, "extract_frames", lambda _: [(0, frame)])
    job = SimpleNamespace(config={"hide_mode": "hide_video_2", "ocr_attack": True})
    with pytest.raises(ModelCapabilityUnavailable):
        orchestrator.run_pipeline(job, "fixture.mp4", manage_job_lifecycle=False)
    assert models.calls == []


def test_classic_hv2_classification_rejects_missing_clip(monkeypatch, models):
    monkeypatch.setattr(model_cache, "_yolo_model", SimpleNamespace(predict=lambda *_args, **_kwargs: []))
    frame = np.zeros((8, 8, 3), dtype=np.uint8)
    monkeypatch.setattr(orchestrator, "get_video_info", lambda _: {
        "width": 8, "height": 8, "total_frames": 1, "fps": 1,
    })
    monkeypatch.setattr(orchestrator, "extract_frames", lambda _: [(0, frame)])
    job = SimpleNamespace(config={"hide_mode": "hide_video_2", "face_attack": True})
    with pytest.raises(ModelCapabilityUnavailable) as raised:
        orchestrator.run_pipeline(job, "fixture.mp4", manage_job_lifecycle=False)
    assert raised.value.capabilities == ("clip_classifier",)
    assert models.calls == []


@pytest.mark.parametrize("module", ["hide_video_2", "hide_video_7"])
def test_scope_covers_variation_finalization(monkeypatch, models, module):
    monkeypatch.setattr(orchestrator, "_run_hv2_streaming_pipeline", lambda **_: {})
    finalizer = "_complete_hv2_job" if module == "hide_video_2" else "complete_hv7_job"
    monkeypatch.setattr(orchestrator, finalizer, lambda *_: model_cache.get_clip_model())
    with pytest.raises(ModelCapabilityUnavailable):
        orchestrator.run_pipeline(SimpleNamespace(config={"hide_mode": module}), "unused", manage_job_lifecycle=False)
    assert models.calls == []


def test_local_scope_does_not_change_concurrent_unrelated_pipeline(monkeypatch, models):
    entered = threading.Event()
    release = threading.Event()

    def scoped_pipeline(**kwargs):
        entered.set()
        assert release.wait(5)
        return model_cache.get_clip_model()

    monkeypatch.setattr(orchestrator, "_run_hv2_streaming_pipeline", scoped_pipeline)
    monkeypatch.setattr(orchestrator, "_run_media_tools_pipeline", lambda *_: model_cache.get_clip_model())
    with ThreadPoolExecutor(max_workers=1) as executor:
        job = SimpleNamespace(config={"hide_mode": "hide_video_7"})
        result = executor.submit(orchestrator.run_pipeline, job, "unused", manage_job_lifecycle=False)
        try:
            assert entered.wait(5)
            other_job = SimpleNamespace(config={"hide_mode": "media_tools"})
            with pytest.raises(DownloadAttempt):
                orchestrator.run_pipeline(other_job, "unused", manage_job_lifecycle=False)
        finally:
            release.set()
        with pytest.raises(ModelCapabilityUnavailable):
            result.result(timeout=5)
    assert len(models.calls) == 1
