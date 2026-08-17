import hashlib
from pathlib import Path

import pytest

from backend.models.artifact_manifest import ModelArtifact, ModelManifest
from backend.models.artifact_sync import ArtifactIntegrityError
from backend.storage.object_store import ObjectMetadata
from scripts.publish_model_release import publish


class Store:
    def __init__(self): self.put_calls = []
    def head(self, key): return None
    def put_file(self, key, path):
        self.put_calls.append(key)
        return ObjectMetadata(key, Path(path).stat().st_size, "etag")


def make_manifest(tmp_path, expected=None):
    source = tmp_path / "model.bin"
    source.write_bytes(b"model")
    digest = expected or hashlib.sha256(b"model").hexdigest()
    return ModelManifest(2, "v1", (ModelArtifact(
        "demo", "v1", str(source), "demo/model.bin", "models/releases/v1/model.bin",
        digest, 5, True,
    ),))


def test_publish_dry_run_never_writes(tmp_path):
    store = Store()
    result = publish(make_manifest(tmp_path), store, dry_run=True)
    assert result.required == 1
    assert result.verified == 1
    assert store.put_calls == []


def test_publish_refuses_source_hash_mismatch(tmp_path):
    store = Store()
    with pytest.raises(ArtifactIntegrityError, match="source_artifact_integrity_failed"):
        publish(make_manifest(tmp_path, "0" * 64), store, dry_run=False)
    assert store.put_calls == []
