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


def test_publish_reuses_only_a_remote_object_with_matching_sha256(tmp_path):
    class ExistingStore(Store):
        def head(self, key): return ObjectMetadata(key, 5, "multipart-etag")
        def download_file(self, _key, destination):
            Path(destination).write_bytes(b"model")

    result = publish(make_manifest(tmp_path), ExistingStore(), dry_run=False)

    assert result.reused == 1


def test_publish_refuses_same_size_remote_object_with_wrong_sha256(tmp_path):
    class CorruptStore(Store):
        def head(self, key): return ObjectMetadata(key, 5, "multipart-etag")
        def download_file(self, _key, destination):
            Path(destination).write_bytes(b"other")

    with pytest.raises(ArtifactIntegrityError, match="remote_artifact_integrity_failed"):
        publish(make_manifest(tmp_path), CorruptStore(), dry_run=False)


def test_publish_refuses_source_hash_mismatch(tmp_path):
    store = Store()
    with pytest.raises(ArtifactIntegrityError, match="source_artifact_integrity_failed"):
        publish(make_manifest(tmp_path, "0" * 64), store, dry_run=False)
    assert store.put_calls == []
