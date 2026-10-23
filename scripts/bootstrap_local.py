#!/usr/bin/env python3
"""Create a protected, local-only HideVideo environment file."""

from __future__ import annotations

import argparse
import os
import secrets
import tempfile
from collections.abc import Mapping
from pathlib import Path


_GENERATED_KEYS = (
    "POSTGRES_PASSWORD",
    "AUTH_SECRET_KEY",
    "ADMIN_PASSWORD",
)
_SERIALIZATION_ORDER = (
    "HIDEVIDEO_ENVIRONMENT",
    "HIDEVIDEO_SELF_HOSTED_PROCESSING",
    "OBJECT_STORAGE_BACKEND",
    "POSTGRES_PASSWORD",
    "AUTH_SECRET_KEY",
    "ADMIN_USERNAME",
    "ADMIN_PASSWORD",
)


def build_local_environment(existing: Mapping[str, str] | None) -> dict[str, str]:
    """Return only approved local keys, preserving previously generated secrets."""

    current = existing or {}
    environment = {
        "HIDEVIDEO_ENVIRONMENT": "local",
        "HIDEVIDEO_SELF_HOSTED_PROCESSING": "1",
        "OBJECT_STORAGE_BACKEND": "disk",
        "ADMIN_USERNAME": current.get("ADMIN_USERNAME", "admin-local@hidevideo.pro"),
    }
    for name in _GENERATED_KEYS:
        value = current.get(name, "").strip()
        environment[name] = value or secrets.token_urlsafe(48)
    return environment


def read_local_environment(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        if name in _SERIALIZATION_ORDER:
            values[name] = value
    return values


def write_local_environment(path: Path, environment: Mapping[str, str]) -> None:
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    content = "".join(f"{name}={environment[name]}\n" for name in _SERIALIZATION_ORDER)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        os.chmod(path, 0o600)
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        temporary.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(".env.local"))
    args = parser.parse_args()
    existing = read_local_environment(args.output)
    write_local_environment(args.output, build_local_environment(existing))
    print(f"Configuração local protegida em {args.output}")
    print("Próximo passo: python scripts/hidevideo_local.py start")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
