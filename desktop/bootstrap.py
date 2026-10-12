"""First-run model preparation for the smaller online installer."""

import hashlib
import json
import shutil
import tempfile
import urllib.request
import zipfile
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


def _download(url: str, target: Path) -> None:
    with urllib.request.urlopen(url, timeout=60) as response, target.open("wb") as output:
        shutil.copyfileobj(response, output, length=1024 * 1024)


def _archive_path(entry: dict, temporary_root: Path, cache: dict[str, Path]) -> Path:
    url = str(entry.get("archive_url") or "")
    expected = str(entry.get("archive_sha256") or "")
    if not url or len(expected) != 64:
        raise ValueError(f"Archive inválido para {entry['id']}")
    if expected not in cache:
        archive = temporary_root / f"{expected}.zip"
        _download(url, archive)
        if _digest(archive) != expected:
            raise ValueError(f"Checksum do archive inválido para {entry['id']}")
        cache[expected] = archive
    return cache[expected]


def prepare_models(
    manifest_path: Path,
    model_root: Path,
    progress_callback: Optional[ProgressCallback] = None,
) -> None:
    entries = json.loads(manifest_path.read_text(encoding="utf-8"))["models"]
    model_root.mkdir(parents=True, exist_ok=True)
    total = len(entries)
    with tempfile.TemporaryDirectory(prefix="hidevideo-model-bootstrap-") as temp_dir:
        temporary_root = Path(temp_dir)
        archives: dict[str, Path] = {}
        for index, entry in enumerate(entries, start=1):
            target = model_root / _relative_model_path(entry["destination"])
            if target.is_file() and _digest(target) == entry["sha256"]:
                if progress_callback:
                    progress_callback(index, total, entry["id"])
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            partial = target.with_suffix(target.suffix + ".part")
            try:
                if entry.get("archive_member"):
                    archive = _archive_path(entry, temporary_root, archives)
                    with zipfile.ZipFile(archive) as bundle, bundle.open(entry["archive_member"]) as source, partial.open("wb") as output:
                        shutil.copyfileobj(source, output, length=1024 * 1024)
                else:
                    url = entry.get("url")
                    if not url:
                        raise ValueError(f"URL ausente para {entry['id']}")
                    _download(url, partial)
                actual = _digest(partial)
                if actual != entry["sha256"]:
                    raise ValueError(
                        f"Checksum inválido para {entry['id']}: esperado {entry['sha256']}, obtido {actual}"
                    )
                partial.replace(target)
            finally:
                partial.unlink(missing_ok=True)
            if progress_callback:
                progress_callback(index, total, entry["id"])
