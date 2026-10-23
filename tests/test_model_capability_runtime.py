from pathlib import Path
import subprocess
import sys

import pytest

from backend.models.capability_catalog import (
    CAPABILITIES,
    required_processor_capabilities,
)
from backend.models.capability_runtime import (
    ensure_capabilities_available,
    inspect_local_capabilities,
)
from backend.models.errors import ModelCapabilityUnavailable


def test_catalog_names_modern_validators_without_making_them_required():
    assert CAPABILITIES["vision_semantic_validator"].model_id == "google/siglip2-base-patch16-384"
    assert CAPABILITIES["ocr_validator"].model_id == "PP-OCRv5"
    assert CAPABILITIES["face_validator"].model_id == "insightface/antelopev2"
    assert CAPABILITIES["speech_validator"].model_id == "whisper-large-v3-turbo"
    assert CAPABILITIES["audio_semantic_validator"].model_id == "laion-clap"
    assert all(not CAPABILITIES[key].required_by_default for key in (
        "vision_semantic_validator", "ocr_validator", "face_validator",
        "speech_validator", "audio_semantic_validator",
    ))
    assert CAPABILITIES["face_validator"].enabled is True
    assert CAPABILITIES["face_validator"].runtime_dependencies == (
        "insightface", "onnxruntime",
    )
    assert all(not CAPABILITIES[key].enabled for key in (
        "vision_semantic_validator", "ocr_validator",
        "speech_validator", "audio_semantic_validator",
    ))


def test_hv2_and_hv7_require_only_processors_explicitly_selected():
    assert required_processor_capabilities({"hide_mode": "hide_video_2"}) == ()
    assert required_processor_capabilities({
        "hide_mode": "hide_video_7", "ocr_attack": True, "face_attack": True,
        "face_ensemble": True,
    }) == ("ocr_processor", "face_processor", "face_ensemble_processor")


def test_image_processor_catalog_covers_the_models_used_by_the_pipeline():
    assert CAPABILITIES["yolo_classifier"].artifacts == ("yolo/yolov8n.pt",)
    assert CAPABILITIES["clip_classifier"].artifacts == ("clip/ViT-B-32.pt",)
    assert "hide_image_1" in CAPABILITIES["yolo_classifier"].modules
    assert "hide_image_1" in CAPABILITIES["clip_classifier"].modules
    for capability in (
        "face_processor", "ocr_processor", "content_classifier_processor",
    ):
        assert "hide_image_2" in CAPABILITIES[capability].modules


@pytest.mark.parametrize(("config", "required"), [
    ({}, ()),
    ({"hide_mode": "hide_video_7"}, ()),
    ({"ocr_attack": True}, ("ocr_processor",)),
    ({"face_attack": True}, ("face_processor",)),
    ({"face_ensemble": True}, ("face_ensemble_processor",)),
    ({"ocr_attack": False, "face_attack": False, "face_ensemble": False}, ()),
    ({"speech_validator": True, "nsfw_attack": True}, ("content_classifier_processor",)),
])
def test_requirement_mapping_uses_only_explicit_processor_flags(config, required):
    assert required_processor_capabilities(config) == required


def test_local_resolver_distinguishes_ready_missing_and_disabled(tmp_path: Path):
    (tmp_path / "ocr").mkdir()
    (tmp_path / "ocr/dbnet_resnet18.pt").write_bytes(b"weights")
    statuses = inspect_local_capabilities(tmp_path, device_class="cpu")
    assert statuses["ocr_processor"].state == "ready"
    assert statuses["face_processor"].state == "missing"
    assert statuses["video_temporal_validator"].state == "disabled"


def test_partial_artifacts_and_directories_are_not_ready(tmp_path):
    (tmp_path / "face").mkdir()
    (tmp_path / "face/arcface_r50.pt").write_bytes(b"weights")
    (tmp_path / "face/face_detector.pt").mkdir()
    status = inspect_local_capabilities(tmp_path, device_class="cpu")["face_processor"]
    assert status.state == "missing"
    assert status.reason == "artifact_missing"


@pytest.mark.parametrize("affected", ["content_classifier_processor", "ocr_processor"])
def test_filesystem_error_is_bounded_per_capability(monkeypatch, tmp_path, affected):
    artifact = tmp_path / "ocr/dbnet_resnet18.pt"
    artifact.parent.mkdir()
    artifact.write_bytes(b"weights")
    inaccessible = tmp_path / CAPABILITIES[affected].artifacts[0]
    is_file = Path.is_file

    def inspect(path):
        if path == inaccessible:
            raise PermissionError(13, "private filesystem detail", str(path))
        return is_file(path)

    monkeypatch.setattr(Path, "is_file", inspect)
    statuses = inspect_local_capabilities(tmp_path, "cpu")
    assert statuses[affected].state == "missing"
    assert statuses[affected].reason == "artifact_unreadable"
    assert str(tmp_path) not in str(statuses)
    if affected != "ocr_processor":
        ensure_capabilities_available(("ocr_processor",), statuses)
        assert statuses["ocr_processor"].state == "ready"
    with pytest.raises(ModelCapabilityUnavailable) as raised:
        ensure_capabilities_available((affected,), statuses)
    assert str(tmp_path) not in str(raised.value)


def test_artifacts_mark_only_integrated_validator_ready(monkeypatch, tmp_path):
    artifacts = (
        "ocr/dbnet_resnet18.pt", "face/arcface_r50.pt", "face/face_detector.pt",
        "face/cosface_r34.pt", "face/adaface_mbv3.pt", "nsfw/nsfw_mobilenetv2.pt",
        "siglip2/model.safetensors", "siglip2/config.json",
        "ppocrv5/inference.pdiparams", "ppocrv5/inference.yml",
        "insightface/antelopev2/glintr100.onnx",
        "insightface/antelopev2/scrfd_10g_bnkps.onnx", "whisper/turbo.pt",
        "clap/music_audioset_epoch_15_esc_90.14.pt",
    )
    for relative in artifacts:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"weights")
    monkeypatch.setattr(
        "backend.models.capability_runtime.importlib.util.find_spec",
        lambda name: object() if name in {"insightface", "onnxruntime"} else None,
    )
    for device in ("cpu", "gpu"):
        statuses = inspect_local_capabilities(tmp_path, device_class=device)
        for capability_id in (
            "ocr_processor", "face_processor", "face_ensemble_processor",
            "content_classifier_processor",
        ):
            status = statuses[capability_id]
            assert status.state == "ready"
            assert status.capability_id == capability_id
            assert status.role == CAPABILITIES[capability_id].role
            assert status.provider == CAPABILITIES[capability_id].provider
            assert status.model_id == CAPABILITIES[capability_id].model_id
        assert statuses["face_validator"].state == "ready"
        for capability_id in (
            "vision_semantic_validator", "ocr_validator",
            "speech_validator", "audio_semantic_validator",
            "video_temporal_validator", "multimodal_auditor",
        ):
            assert statuses[capability_id].state == "disabled"
            assert statuses[capability_id].reason == "runtime_not_integrated"
        ensure_capabilities_available(("ocr_processor", "face_processor"), statuses)


def test_integrated_validator_reports_missing_runtime_dependency(monkeypatch, tmp_path):
    for relative in CAPABILITIES["face_validator"].artifacts:
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"weights")
    monkeypatch.setattr(
        "backend.models.capability_runtime.importlib.util.find_spec",
        lambda name: None if name == "onnxruntime" else object(),
    )

    status = inspect_local_capabilities(tmp_path, "cpu")["face_validator"]

    assert status.state == "missing"
    assert status.reason == "runtime_dependency_missing"


def test_unknown_device_is_incompatible_and_disabled_has_priority(tmp_path):
    statuses = inspect_local_capabilities(tmp_path, device_class="unsupported")
    assert statuses["ocr_processor"].state == "incompatible"
    assert statuses["ocr_processor"].reason == "device_unsupported"
    assert statuses["video_temporal_validator"].state == "disabled"
    assert statuses["multimodal_auditor"].state == "disabled"


def test_preflight_reports_all_missing_capabilities_without_paths():
    statuses = {
        "ocr_processor": {"state": "missing", "reason": "artifact_missing"},
        "face_processor": {"state": "incompatible", "reason": "device_unsupported"},
    }
    with pytest.raises(ModelCapabilityUnavailable) as raised:
        ensure_capabilities_available(("ocr_processor", "face_processor"), statuses)
    assert raised.value.capabilities == ("ocr_processor", "face_processor")
    assert "/" not in str(raised.value)


def test_unknown_capability_is_never_treated_as_ready():
    with pytest.raises(ModelCapabilityUnavailable) as raised:
        ensure_capabilities_available(("unknown_processor",), {})
    assert raised.value.capabilities == ("unknown_processor",)


def test_unknown_capability_cannot_be_enabled_by_a_dictionary_status():
    with pytest.raises(ModelCapabilityUnavailable) as raised:
        ensure_capabilities_available(("unknown_processor",), {
            "unknown_processor": {"state": "ready"},
        })
    assert raised.value.capabilities == ("unknown_processor",)


@pytest.mark.parametrize("state", ["missing", "incompatible", "disabled", "optional", "", None])
def test_only_ready_dictionary_statuses_allow_required_processing(state):
    with pytest.raises(ModelCapabilityUnavailable) as raised:
        ensure_capabilities_available(("ocr_processor",), {
            "ocr_processor": {"state": state, "reason": "/private/model/token"},
        })
    assert raised.value.capabilities == ("ocr_processor",)
    assert str(raised.value) == "model_capability_unavailable:ocr_processor"


def test_ready_dictionary_and_empty_requirements_do_not_block():
    ensure_capabilities_available(("ocr_processor",), {"ocr_processor": {"state": "ready"}})
    ensure_capabilities_available((), {})


def test_inspection_does_not_import_frameworks_or_application_config(tmp_path):
    script = """
import builtins
import sys
original_import = builtins.__import__
def local_only_import(name, *args, **kwargs):
    if name.split('.')[0] in {'torch', 'torchvision', 'transformers', 'paddle', 'onnxruntime', 'whisper', 'laion_clap'} or name == 'backend.config':
        raise AssertionError('inspection imported a framework or application config')
    return original_import(name, *args, **kwargs)
builtins.__import__ = local_only_import
from backend.models.capability_runtime import inspect_local_capabilities
statuses = inspect_local_capabilities(sys.argv[1], device_class='cpu')
assert statuses['ocr_processor'].state == 'missing'
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)],
        cwd=Path(__file__).resolve().parent.parent,
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
