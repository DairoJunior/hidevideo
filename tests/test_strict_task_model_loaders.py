"""Named task models require complete local trained artifacts."""

import importlib
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
import torch

from backend.models.errors import ModelCapabilityUnavailable


LOADERS = [
    ("ocr_wrapper", "get_ocr_model", "DBNetDetector", "_ocr_model", "ocr_processor", "ocr/dbnet_resnet18.pt"),
    ("face_wrapper", "get_face_model", "ArcFaceModel", "_face_model", "face_processor", "face/arcface_r50.pt"),
    ("face_wrapper", "get_face_detector", "LightFaceDetector", "_face_detector", "face_processor", "face/face_detector.pt"),
    ("face_wrapper", "get_cosface_model", "CosFaceModel", "_cosface_model", "face_ensemble_processor", "face/cosface_r34.pt"),
    ("face_wrapper", "get_adaface_model", "AdaFaceModel", "_adaface_model", "face_ensemble_processor", "face/adaface_mbv3.pt"),
    ("nsfw_wrapper", "get_nsfw_model", "NSFWClassifier", "_nsfw_model", "content_classifier_processor", "nsfw/nsfw_mobilenetv2.pt"),
]


class _TinyTaskModel(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.trained_head = torch.nn.Parameter(torch.zeros(1))


@pytest.fixture(params=LOADERS, ids=[row[1] for row in LOADERS])
def loader(request, monkeypatch, tmp_path):
    module_name, loader_name, constructor_name, cache_name, capability, artifact = request.param
    module = importlib.import_module("backend.models." + module_name)
    monkeypatch.setattr(module, "MODELS_DIR", tmp_path)
    monkeypatch.setattr(module, cache_name, None)
    monkeypatch.setattr(module, "get_device", lambda: torch.device("cpu"))
    constructions = []

    def construct():
        constructions.append(True)
        return _TinyTaskModel()

    monkeypatch.setattr(module, constructor_name, construct)
    return SimpleNamespace(
        module=module, load=getattr(module, loader_name), cache_name=cache_name,
        capability=capability, artifact=artifact, root=tmp_path,
        constructions=constructions,
    )


@pytest.mark.parametrize("artifact_kind", ["absent", "directory"])
def test_named_task_loader_rejects_missing_weights_before_construction(loader, artifact_kind):
    if artifact_kind == "directory":
        (loader.root / loader.artifact).mkdir(parents=True)
        (loader.root / loader.artifact.split("/")[-1]).mkdir()

    with pytest.raises(ModelCapabilityUnavailable) as raised:
        loader.load()

    assert raised.value.capabilities == (loader.capability,)
    assert str(loader.root) not in str(raised.value)
    assert loader.constructions == []
    assert getattr(loader.module, loader.cache_name) is None


@pytest.mark.parametrize("layout", ["catalog", "legacy"])
def test_filesystem_inspection_failure_is_path_safe(loader, monkeypatch, layout):
    inaccessible_path = loader.root / (
        loader.artifact if layout == "catalog" else loader.artifact.split("/")[-1]
    )

    def inspect(path):
        if path == inaccessible_path:
            raise PermissionError(13, "Permission denied", str(path))
        return False

    monkeypatch.setattr(Path, "is_file", inspect)
    with pytest.raises(ModelCapabilityUnavailable) as raised:
        loader.load()

    assert raised.value.capabilities == (loader.capability,)
    assert str(loader.root) not in str(raised.value)
    assert "Permission denied" not in str(raised.value)
    assert raised.value.__suppress_context__ is True
    assert raised.value.__cause__ is None
    assert loader.constructions == []
    assert getattr(loader.module, loader.cache_name) is None


@pytest.mark.parametrize("layout", ["catalog", "legacy", "both"])
def test_named_task_loader_loads_exact_artifact_and_caches_trained_model(loader, monkeypatch, layout):
    catalog = loader.root / loader.artifact
    legacy = loader.root / catalog.name
    for path in ([catalog] if layout == "catalog" else [legacy] if layout == "legacy" else [catalog, legacy]):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"trained artifact")
    expected_path = legacy if layout == "legacy" else catalog

    def read_state(path, *, map_location, weights_only):
        assert path == expected_path
        assert map_location == torch.device("cpu")
        assert weights_only is True
        return {"trained_head": torch.tensor([7.0])}

    monkeypatch.setattr(loader.module.torch, "load", read_state)
    model = loader.load()

    assert model.trained_head.item() == 7.0
    assert model.training is False
    assert loader.load() is model
    assert len(loader.constructions) == 1


@pytest.mark.parametrize("failure", ["unreadable", "incomplete"])
def test_failed_task_weight_load_is_safe_and_does_not_cache_random_model(loader, monkeypatch, failure):
    artifact = loader.root / loader.artifact
    artifact.parent.mkdir(parents=True)
    artifact.write_bytes(b"invalid artifact")

    def read_state(*args, **kwargs):
        if failure == "unreadable":
            raise OSError(f"Cannot read private model path {artifact}")
        return {}

    monkeypatch.setattr(loader.module.torch, "load", read_state)
    with pytest.raises(ModelCapabilityUnavailable) as raised:
        loader.load()
    assert raised.value.capabilities == (loader.capability,)
    assert str(artifact) not in str(raised.value)
    assert getattr(loader.module, loader.cache_name) is None

    monkeypatch.setattr(loader.module.torch, "load", lambda *args, **kwargs: {"trained_head": torch.tensor([9.0])})
    assert loader.load().trained_head.item() == 9.0


@pytest.mark.parametrize(
    ("module_name", "constructor_name", "backbone_name", "weights_name"),
    [
        ("ocr_wrapper", "DBNetDetector", "resnet18", "ResNet18_Weights"),
        ("face_wrapper", "ArcFaceModel", "resnet50", "ResNet50_Weights"),
        ("face_wrapper", "CosFaceModel", "resnet34", "ResNet34_Weights"),
        ("face_wrapper", "AdaFaceModel", "mobilenet_v3_large", "MobileNet_V3_Large_Weights"),
        ("face_wrapper", "LightFaceDetector", "mobilenet_v2", "MobileNet_V2_Weights"),
        ("nsfw_wrapper", "NSFWClassifier", "mobilenet_v2", "MobileNet_V2_Weights"),
    ],
)
def test_task_architecture_construction_never_requests_pretrained_downloads(monkeypatch, module_name, constructor_name, backbone_name, weights_name):
    class ConstructionReached(Exception):
        pass

    def construct_backbone(*, weights):
        assert weights is None, "Task artifacts must supply all weights locally"
        raise ConstructionReached

    torchvision = ModuleType("torchvision")
    models = ModuleType("torchvision.models")
    setattr(models, backbone_name, construct_backbone)
    setattr(models, weights_name, SimpleNamespace(DEFAULT=object()))
    torchvision.models = models
    monkeypatch.setitem(sys.modules, "torchvision", torchvision)
    monkeypatch.setitem(sys.modules, "torchvision.models", models)
    module = importlib.import_module("backend.models." + module_name)

    with pytest.raises(ConstructionReached):
        getattr(module, constructor_name)()
