"""Atomic, streaming synchronization of immutable model artifacts."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from backend.models.artifact_manifest import ModelArtifact, ModelManifest


class ArtifactIntegrityError(RuntimeError):
    pass


@dataclass(frozen=True)
class SyncReport:
    verified: int
    downloaded: int
    bytes_downloaded: int
    errors: tuple[str, ...] = ()


def _digest(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def _valid(path: Path, artifact: ModelArtifact) -> bool:
    if not path.is_file() or path.stat().st_size != artifact.size_bytes:
        return False
    size, checksum = _digest(path)
    return size == artifact.size_bytes and checksum == artifact.sha256


class ArtifactSynchronizer:
    def __init__(self, object_store):
        self.store = object_store

    def sync(self, manifest: ModelManifest, root: str | Path) -> SyncReport:
        cache_root = Path(root).resolve()
        cache_root.mkdir(parents=True, exist_ok=True)
        verified = downloaded = bytes_downloaded = 0
        for artifact in manifest.artifacts:
            target = (cache_root / artifact.destination).resolve()
            if cache_root != target and cache_root not in target.parents:
                raise ArtifactIntegrityError("artifact_destination_escape")
            if _valid(target, artifact):
                verified += 1
                continue
            remote = self.store.head(artifact.r2_key)
            if remote is None:
                raise ArtifactIntegrityError("remote_artifact_missing")
            if remote.size != artifact.size_bytes:
                raise ArtifactIntegrityError("remote_artifact_size_mismatch")
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(f"{target.name}.partial-{uuid4().hex}")
            try:
                self.store.download_file(artifact.r2_key, temporary)
                if not _valid(temporary, artifact):
                    raise ArtifactIntegrityError("artifact_integrity_failed")
                with temporary.open("rb") as stream:
                    os.fsync(stream.fileno())
                os.replace(temporary, target)
                downloaded += 1
                bytes_downloaded += artifact.size_bytes
                verified += 1
            finally:
                temporary.unlink(missing_ok=True)
        return SyncReport(verified, downloaded, bytes_downloaded)
