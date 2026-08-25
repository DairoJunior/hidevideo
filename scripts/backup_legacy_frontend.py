#!/usr/bin/env python3
"""Create a deterministic, credential-free backup of the legacy frontend."""

from __future__ import annotations

import argparse
import hashlib
import shutil
from pathlib import Path


EXCLUDED_NAMES = {".env", "node_modules", ".next", "__pycache__"}


def _is_excluded(relative: Path) -> bool:
    return any(part in EXCLUDED_NAMES or part.startswith(".env") for part in relative.parts)


def create_backup(source: Path, destination: Path, commit: str) -> Path:
    source = source.resolve()
    destination = destination.resolve()
    if destination.exists():
        raise FileExistsError(f"backup_destination_exists:{destination}")
    if not source.is_dir():
        raise NotADirectoryError(f"frontend_source_missing:{source}")

    target = destination / "frontend"
    for item in sorted(source.rglob("*")):
        relative = item.relative_to(source)
        if _is_excluded(relative) or item.is_symlink():
            continue
        if item.is_file():
            output = target / relative
            output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, output)

    lines = ["HideVideo legacy frontend backup", f"commit={commit}"]
    for item in sorted(target.rglob("*")):
        if item.is_file():
            digest = hashlib.sha256(item.read_bytes()).hexdigest()
            lines.append(f"{digest}  frontend/{item.relative_to(target)}")

    destination.mkdir(parents=True, exist_ok=True)
    manifest = destination / "BACKUP-MANIFEST.txt"
    manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--destination", required=True, type=Path)
    parser.add_argument("--commit", required=True)
    args = parser.parse_args()
    manifest = create_backup(args.source, args.destination, args.commit)
    print(manifest)


if __name__ == "__main__":
    main()
