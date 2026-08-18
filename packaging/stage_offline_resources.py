#!/usr/bin/env python3
"""Validate and stage the exact model assets used by offline packages."""

import argparse
import hashlib
import json
import os
import shutil
import urllib.request
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST = PROJECT_ROOT / "packaging" / "model_manifest.json"


def digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def source_path(raw: str) -> Path:
    expanded = raw.replace("${PROJECT_ROOT}", str(PROJECT_ROOT))
    expanded = expanded.replace("${HOME}", str(Path.home()))
    return Path(os.path.expandvars(expanded)).expanduser()


def ensure_source(entry: dict, download_missing: bool) -> Path:
    source = source_path(entry["source"])
    if not source.is_file() and download_missing and entry.get("url"):
        source.parent.mkdir(parents=True, exist_ok=True)
        partial = source.with_suffix(source.suffix + ".part")
        urllib.request.urlretrieve(entry["url"], partial)
        partial.replace(source)
    if not source.is_file():
        raise FileNotFoundError(f"Modelo ausente: {entry['id']} ({source})")
    actual = digest(source)
    if actual != entry["sha256"]:
        raise ValueError(
            f"Checksum inválido para {entry['id']}: esperado {entry['sha256']}, obtido {actual}"
        )
    return source


def stage(manifest_path: Path, destination: Path, download_missing: bool) -> None:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in manifest["models"]:
        source = ensure_source(entry, download_missing)
        # Manifest destinations are relative to the runtime model cache. The
        # offline application bundle keeps that cache below Resources/models.
        target = destination / "models" / entry["destination"]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        print(f"{entry['id']}: {target}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--destination", type=Path, default=PROJECT_ROOT / "build" / "offline-resources")
    parser.add_argument("--download-missing", action="store_true")
    args = parser.parse_args()
    stage(args.manifest, args.destination, args.download_missing)


if __name__ == "__main__":
    main()
