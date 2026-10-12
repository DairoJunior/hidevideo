import json
from pathlib import Path

import pytest

from backend.models.artifact_manifest import ModelManifest, validate_manifest
from importlib.util import module_from_spec, spec_from_file_location


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "packaging" / "model_manifest.json"


def test_production_manifest_declares_eighteen_immutable_r2_artifacts():
    manifest = ModelManifest.load(MANIFEST)

    assert manifest.schema_version == 2
    assert manifest.release == "2026.10.12.1"
    assert len(manifest.artifacts) == 18
    assert sum(item.size_bytes for item in manifest.artifacts) == 2_260_742_164
    for item in manifest.artifacts:
        assert item.version == "2026.10.12.1"
        assert item.r2_key.startswith("models/releases/2026.10.12.1/")
        assert item.size_bytes > 0
        assert len(item.sha256) == 64
        assert item.required is True


def test_manifest_rejects_duplicate_r2_keys(tmp_path):
    raw = json.loads(MANIFEST.read_text(encoding="utf-8"))
    raw["models"][1]["r2_key"] = raw["models"][0]["r2_key"]
    duplicate = tmp_path / "duplicate.json"
    duplicate.write_text(json.dumps(raw), encoding="utf-8")

    with pytest.raises(ValueError, match="duplicate_r2_key"):
        validate_manifest(ModelManifest.load(duplicate))


def test_manifest_rejects_unsafe_destination(tmp_path):
    raw = json.loads(MANIFEST.read_text(encoding="utf-8"))
    raw["models"][0]["destination"] = "../escape.pt"
    unsafe = tmp_path / "unsafe.json"
    unsafe.write_text(json.dumps(raw), encoding="utf-8")

    with pytest.raises(ValueError, match="unsafe_destination"):
        ModelManifest.load(unsafe)


def test_offline_packager_stages_cache_relative_destinations_under_models(tmp_path):
    spec = spec_from_file_location(
        "stage_offline_resources", ROOT / "packaging" / "stage_offline_resources.py"
    )
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    source = tmp_path / "tiny.pt"
    source.write_bytes(b"model")
    import hashlib
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"models": [{
        "id": "tiny", "source": str(source), "destination": "whisper/tiny.pt",
        "sha256": hashlib.sha256(b"model").hexdigest(),
    }]}), encoding="utf-8")

    output = tmp_path / "offline"
    module.stage(manifest, output, download_missing=False)

    assert (output / "models" / "whisper" / "tiny.pt").read_bytes() == b"model"


def test_offline_packager_can_stage_a_verified_archive_member(tmp_path):
    spec = spec_from_file_location(
        "stage_offline_resources_archive", ROOT / "packaging" / "stage_offline_resources.py"
    )
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    import hashlib
    import zipfile

    archive = tmp_path / "models.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("pack/model.onnx", b"verified-onnx")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"models": [{
        "id": "archive-model",
        "source": str(tmp_path / "cache/model.onnx"),
        "destination": "insightface/model.onnx",
        "sha256": hashlib.sha256(b"verified-onnx").hexdigest(),
        "archive_url": archive.as_uri(),
        "archive_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
        "archive_member": "pack/model.onnx",
    }]}), encoding="utf-8")

    output = tmp_path / "offline"
    module.stage(manifest, output, download_missing=True)

    assert (output / "models/insightface/model.onnx").read_bytes() == b"verified-onnx"
