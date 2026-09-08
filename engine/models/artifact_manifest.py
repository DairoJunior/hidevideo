"""Strict, immutable model artifact manifest used by web workers."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Iterable


_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_SAFE_TOKEN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._/-]*$")


@dataclass(frozen=True)
class ModelArtifact:
    id: str
    version: str
    source: str
    destination: str
    r2_key: str
    sha256: str
    size_bytes: int
    required: bool
    modules: tuple[str, ...] = ()
    runtime_constraint: str = ""


@dataclass(frozen=True)
class ModelManifest:
    schema_version: int
    release: str
    artifacts: tuple[ModelArtifact, ...]

    def for_modules(self, modules: Iterable[str]) -> "ModelManifest":
        """Return a manifest containing only artifacts used by ``modules``.

        Lets a resource-profiled worker (e.g. a cpu-only Runpod pool that never
        runs hide_video_1/3) sync and warm only the weights it actually
        needs, instead of the full release — the whisper pool's ~215MB
        instead of the full ~1.96GB, the cpu pool's ~0 bytes instead of
        either.
        """
        wanted = frozenset(modules)
        return ModelManifest(
            schema_version=self.schema_version,
            release=self.release,
            artifacts=tuple(
                artifact for artifact in self.artifacts
                if wanted & frozenset(artifact.modules)
            ),
        )

    @classmethod
    def load(cls, path: str | Path) -> "ModelManifest":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        manifest = cls(
            schema_version=int(raw["schema_version"]),
            release=str(raw["release"]),
            artifacts=tuple(
                ModelArtifact(
                    id=str(item["id"]),
                    version=str(item["version"]),
                    source=str(item["source"]),
                    destination=str(item["destination"]),
                    r2_key=str(item["r2_key"]),
                    sha256=str(item["sha256"]),
                    size_bytes=int(item["size_bytes"]),
                    required=bool(item["required"]),
                    modules=tuple(item.get("modules", ())),
                    runtime_constraint=str(item.get("runtime_constraint", "")),
                )
                for item in raw["models"]
            ),
        )
        return validate_manifest(manifest)


def _safe_relative(value: str, reason: str) -> None:
    path = PurePosixPath(value)
    if (
        not value
        or path.is_absolute()
        or ".." in path.parts
        or not _SAFE_TOKEN.fullmatch(value)
    ):
        raise ValueError(reason)


def validate_manifest(manifest: ModelManifest) -> ModelManifest:
    if manifest.schema_version != 2:
        raise ValueError("unsupported_manifest_schema")
    if not manifest.release or len(manifest.release) > 64:
        raise ValueError("invalid_release")
    ids: set[str] = set()
    keys: set[str] = set()
    destinations: set[str] = set()
    for item in manifest.artifacts:
        if item.id in ids:
            raise ValueError("duplicate_model_id")
        if item.r2_key in keys:
            raise ValueError("duplicate_r2_key")
        if item.destination in destinations:
            raise ValueError("duplicate_destination")
        _safe_relative(item.destination, "unsafe_destination")
        _safe_relative(item.r2_key, "unsafe_r2_key")
        if not item.r2_key.startswith(f"models/releases/{manifest.release}/"):
            raise ValueError("r2_key_outside_release")
        if item.version != manifest.release:
            raise ValueError("artifact_version_mismatch")
        if item.size_bytes <= 0:
            raise ValueError("invalid_artifact_size")
        if not _SHA256.fullmatch(item.sha256):
            raise ValueError("invalid_artifact_sha256")
        ids.add(item.id)
        keys.add(item.r2_key)
        destinations.add(item.destination)
    if not manifest.artifacts:
        raise ValueError("empty_manifest")
    return manifest


def required_artifacts(manifest: ModelManifest) -> Iterable[ModelArtifact]:
    return (artifact for artifact in manifest.artifacts if artifact.required)
