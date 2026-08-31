#!/usr/bin/env python3
"""Explicit administrator import for a pinned ASR checkpoint (never job-time)."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.audio.asr_registry import aggregate_sha256, checkpoint_for


def import_checkpoint(artifact_id: str, model_root: Path, snapshot_downloader=None) -> Path:
    record = next((item for item in (checkpoint_for("xlsr", "pt"),) if item and item["artifact_id"] == artifact_id), None)
    if record is None:
        raise ValueError("unknown_asr_artifact")
    if snapshot_downloader is None:
        from huggingface_hub import snapshot_download
        snapshot_downloader = snapshot_download
    root = Path(model_root)
    destination = root / record["destination"]
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix=f".{artifact_id}-", dir=destination.parent))
    try:
        snapshot_downloader(
            repo_id=record["repository"], revision=record["revision"], local_dir=str(temp),
            allow_patterns=["*.json", "*.txt", "*.bin", "*.safetensors"],
        )
        sha256 = aggregate_sha256(temp)
        size_bytes = sum(path.stat().st_size for path in temp.rglob("*") if path.is_file())
        (temp / ".hidevideo-artifact.json").write_text(json.dumps({
            "artifact_id": artifact_id,
            "repository": record["repository"],
            "revision": record["revision"],
            "sha256": sha256,
            "size_bytes": size_bytes,
            "license": record["license"],
        }, indent=2), encoding="utf-8")
        if destination.exists():
            raise FileExistsError(f"checkpoint_already_exists:{destination}")
        os.replace(temp, destination)
        return destination
    except Exception:
        shutil.rmtree(temp, ignore_errors=True)
        raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("artifact_id", choices=["xlsr-pt-br"])
    parser.add_argument("--model-root", required=True, type=Path)
    parser.add_argument("--confirm", required=True, choices=["INSTALAR"])
    args = parser.parse_args()
    print(import_checkpoint(args.artifact_id, args.model_root))


if __name__ == "__main__":
    main()
