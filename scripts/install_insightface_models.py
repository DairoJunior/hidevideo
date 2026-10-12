#!/usr/bin/env python3
"""Install the authorized AntelopeV2 runtime files outside request handling."""

from __future__ import annotations

import argparse
import hashlib
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path


ARCHIVE_URL = "https://github.com/deepinsight/insightface/releases/download/model-zoo/antelopev2.zip"
ARCHIVE_SHA256 = "8e182f14fc6e80b3bfa375b33eb6cff7ee05d8ef7633e738d1c89021dcf0c5c5"
ARTIFACTS = {
    "glintr100.onnx": (
        260_665_334,
        "4ab1d6435d639628a6f3e5008dd4f929edf4c4124b1a7169e1048f9fef534cdf",
    ),
    "scrfd_10g_bnkps.onnx": (
        16_923_827,
        "5838f7fe053675b1c7a08b633df49e7af5495cee0493c7dcf6697200b85b5b91",
    ),
}


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download(url: str, target: Path) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "HideVideo-model-installer/1"})
    with urllib.request.urlopen(request, timeout=120) as response, target.open("wb") as output:
        shutil.copyfileobj(response, output, length=8 * 1024 * 1024)


def install(destination: str | Path) -> tuple[Path, ...]:
    destination = Path(destination).expanduser().resolve()
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="hidevideo-antelope-") as temporary_dir:
        archive_path = Path(temporary_dir) / "antelopev2.zip"
        _download(ARCHIVE_URL, archive_path)
        if _digest(archive_path) != ARCHIVE_SHA256:
            raise ValueError("insightface_archive_integrity_failed")
        installed = []
        with zipfile.ZipFile(archive_path) as archive:
            for filename, (expected_size, expected_sha256) in ARTIFACTS.items():
                member = f"antelopev2/{filename}"
                info = archive.getinfo(member)
                if info.file_size != expected_size:
                    raise ValueError(f"insightface_artifact_size_failed:{filename}")
                partial = destination / f".{filename}.partial"
                try:
                    with archive.open(info) as source, partial.open("wb") as output:
                        shutil.copyfileobj(source, output, length=8 * 1024 * 1024)
                    if partial.stat().st_size != expected_size or _digest(partial) != expected_sha256:
                        raise ValueError(f"insightface_artifact_integrity_failed:{filename}")
                    target = destination / filename
                    partial.replace(target)
                    installed.append(target)
                finally:
                    partial.unlink(missing_ok=True)
    return tuple(installed)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--destination",
        type=Path,
        default=Path.home() / ".cache/hidevideo/insightface/antelopev2",
    )
    args = parser.parse_args()
    installed = install(args.destination)
    for path in installed:
        print(f"installed={path}")


if __name__ == "__main__":
    main()
