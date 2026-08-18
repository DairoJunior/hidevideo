#!/usr/bin/env python3
"""Seed the local offline model cache from an already trusted directory."""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
import uuid
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.models.artifact_manifest import ModelManifest, required_artifacts


def _copy_verified(source: Path, destination: Path, expected_size: int, expected_sha: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.partial")
    digest = hashlib.sha256()
    copied = 0
    try:
        with source.open("rb") as input_stream, temporary.open("xb") as output_stream:
            for chunk in iter(lambda: input_stream.read(1024 * 1024), b""):
                output_stream.write(chunk)
                digest.update(chunk)
                copied += len(chunk)
            output_stream.flush()
            os.fsync(output_stream.fileno())
        if copied != expected_size:
            raise ValueError("Model artifact size verification failed")
        if digest.hexdigest() != expected_sha:
            raise ValueError("Model artifact SHA-256 verification failed")
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def seed_models(manifest_path: Path, source_root: Path, destination_root: Path) -> int:
    manifest = ModelManifest.load(manifest_path)
    source_root = source_root.resolve()
    destination_root = destination_root.resolve()
    verified = 0
    for artifact in required_artifacts(manifest):
        source = (source_root / artifact.destination).resolve()
        destination = (destination_root / artifact.destination).resolve()
        if source_root not in source.parents or destination_root not in destination.parents:
            raise ValueError("Model artifact path escapes configured root")
        if not source.is_file():
            raise FileNotFoundError(f"Missing local source for model {artifact.id}")
        _copy_verified(source, destination, artifact.size_bytes, artifact.sha256)
        verified += 1
    return verified


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("packaging/model_manifest.json"))
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument(
        "--destination", type=Path, default=Path(".local-data/model_weights")
    )
    args = parser.parse_args()
    count = seed_models(args.manifest, args.source, args.destination)
    print(f"Modelos locais verificados: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
