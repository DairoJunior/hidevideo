"""First-run model preparation for the smaller online installer."""

import hashlib
import json
import urllib.request
from pathlib import Path
from typing import Callable, Optional


ProgressCallback = Callable[[int, int, str], None]


def _digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _relative_model_path(destination: str) -> Path:
    path = Path(destination)
    parts = path.parts[1:] if path.parts and path.parts[0] == "models" else path.parts
    return Path(*parts)


def prepare_models(
    manifest_path: Path,
    model_root: Path,
    progress_callback: Optional[ProgressCallback] = None,
) -> None:
    entries = json.loads(manifest_path.read_text(encoding="utf-8"))["models"]
    model_root.mkdir(parents=True, exist_ok=True)
    total = len(entries)
    for index, entry in enumerate(entries, start=1):
        target = model_root / _relative_model_path(entry["destination"])
        if target.is_file() and _digest(target) == entry["sha256"]:
            if progress_callback:
                progress_callback(index, total, entry["id"])
            continue
        url = entry.get("url")
        if not url:
            raise ValueError(f"URL ausente para {entry['id']}")
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(target.suffix + ".part")
        with urllib.request.urlopen(url, timeout=60) as response, partial.open("wb") as output:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                output.write(chunk)
        actual = _digest(partial)
        if actual != entry["sha256"]:
            partial.unlink(missing_ok=True)
            raise ValueError(
                f"Checksum inválido para {entry['id']}: esperado {entry['sha256']}, obtido {actual}"
            )
        partial.replace(target)
        if progress_callback:
            progress_callback(index, total, entry["id"])

