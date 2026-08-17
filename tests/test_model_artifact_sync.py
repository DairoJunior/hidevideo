import hashlib
from pathlib import Path

import pytest

from backend.models.artifact_manifest import ModelArtifact, ModelManifest
from backend.models.artifact_sync import ArtifactIntegrityError, ArtifactSynchronizer
from backend.storage.object_store import ObjectMetadata


class Store:
    def __init__(self, payload: bytes):
        self.payload = payload
        self.downloads = []

    def head(self, key):
        return ObjectMetadata(key, len(self.payload), "etag")

    def download_file(self, key, destination):
        self.downloads.append(key)
        Path(destination).write_bytes(self.payload)
        return self.head(key)


def manifest_for(payload=b"verified-model"):
    artifact = ModelArtifact(
        id="demo", version="v1", source="demo.bin", destination="demo/model.bin",
        r2_key="models/releases/v1/demo.bin", sha256=hashlib.sha256(payload).hexdigest(),
        size_bytes=len(payload), required=True,
    )
    return ModelManifest(2, "v1", (artifact,)), artifact


def test_valid_cached_artifact_is_not_downloaded(tmp_path):
    manifest, artifact = manifest_for()
    target = tmp_path / artifact.destination
    target.parent.mkdir(parents=True)
    target.write_bytes(b"verified-model")
    store = Store(b"verified-model")
    report = ArtifactSynchronizer(store).sync(manifest, tmp_path)
    assert report.downloaded == 0
    assert report.verified == 1
    assert store.downloads == []


def test_corrupt_download_never_replaces_active_file(tmp_path):
    manifest, artifact = manifest_for()
    target = tmp_path / artifact.destination
    target.parent.mkdir(parents=True)
    target.write_bytes(b"previous")
    with pytest.raises(ArtifactIntegrityError, match="artifact_integrity_failed"):
        ArtifactSynchronizer(Store(b"corrupt-model!")).sync(manifest, tmp_path)
    assert target.read_bytes() == b"previous"
    assert not list(target.parent.glob("*.partial-*"))


def test_missing_or_wrong_sized_remote_object_fails_before_download(tmp_path):
    manifest, _ = manifest_for()
    store = Store(b"short")
    with pytest.raises(ArtifactIntegrityError, match="remote_artifact_size_mismatch"):
        ArtifactSynchronizer(store).sync(manifest, tmp_path)
    assert store.downloads == []
