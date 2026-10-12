#!/usr/bin/env python3
"""Publish a locally verified immutable model release to private R2."""

from __future__ import annotations

import argparse
import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.models.artifact_manifest import ModelManifest
from backend.models.artifact_sync import ArtifactIntegrityError
from backend.storage.object_store import ObjectStore


@dataclass(frozen=True)
class PublishReport:
    required: int
    verified: int
    uploaded: int
    reused: int


def _source_path(source: str, source_root: str | Path | None = None) -> Path:
    values = dict(os.environ)
    values["HOME"] = str(Path.home())
    if source_root:
        values["PROJECT_ROOT"] = str(Path(source_root).resolve())
    elif "PROJECT_ROOT" not in values:
        values["PROJECT_ROOT"] = str(Path.cwd().resolve())
    expanded = source
    for name, value in values.items():
        expanded = expanded.replace("${" + name + "}", value)
    return Path(expanded).expanduser().resolve()


def _hash(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


def publish(manifest: ModelManifest, store, *, dry_run=False, source_root=None) -> PublishReport:
    verified = uploaded = reused = 0
    for artifact in manifest.artifacts:
        source = _source_path(artifact.source, source_root)
        if not source.is_file():
            raise FileNotFoundError(f"source_artifact_missing:{artifact.id}")
        size, checksum = _hash(source)
        if size != artifact.size_bytes or checksum != artifact.sha256:
            raise ArtifactIntegrityError(f"source_artifact_integrity_failed:{artifact.id}")
        verified += 1
        remote = store.head(artifact.r2_key)
        if remote is not None and remote.size == artifact.size_bytes:
            with TemporaryDirectory(prefix="hidevideo-release-verify-") as directory:
                downloaded = Path(directory) / "artifact"
                store.download_file(artifact.r2_key, downloaded)
                remote_size, remote_checksum = _hash(downloaded)
            if remote_size != artifact.size_bytes or remote_checksum != artifact.sha256:
                raise ArtifactIntegrityError(
                    f"remote_artifact_integrity_failed:{artifact.id}"
                )
            reused += 1
            continue
        if not dry_run:
            uploaded_meta = store.put_file(artifact.r2_key, source)
            if uploaded_meta.size != artifact.size_bytes:
                raise ArtifactIntegrityError(f"remote_artifact_size_mismatch:{artifact.id}")
            uploaded += 1
    return PublishReport(sum(1 for item in manifest.artifacts if item.required), verified, uploaded, reused)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default="packaging/model_manifest.json")
    parser.add_argument("--source-root")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--seed-db", action="store_true")
    parser.add_argument("--activate", action="store_true")
    args = parser.parse_args()
    manifest = ModelManifest.load(args.manifest)
    if args.dry_run:
        class DryRunStore:
            @staticmethod
            def head(_key):
                return None
        store = DryRunStore()
    else:
        store = ObjectStore.from_environment()
    report = publish(manifest, store, dry_run=args.dry_run, source_root=args.source_root)
    if args.seed_db:
        if args.dry_run:
            parser.error("--seed-db cannot be combined with --dry-run")
        from backend.models.artifact_repository import PostgresModelRepository
        from backend.persistence.database import get_database
        manifest_digest = hashlib.sha256(Path(args.manifest).read_bytes()).hexdigest()
        PostgresModelRepository(get_database()).seed_manifest(
            manifest, manifest_digest, activate=args.activate,
        )
    print(f"release={manifest.release} verified={report.verified} uploaded={report.uploaded} reused={report.reused}")


if __name__ == "__main__":
    main()
