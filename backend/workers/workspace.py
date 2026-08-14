"""Bounded per-job temporary workspaces."""

import shutil
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def job_workspace(root: Path, job_id: str):
    base = Path(root).resolve()
    base.mkdir(parents=True, exist_ok=True)
    path = (base / job_id).resolve()
    if path.parent != base:
        raise ValueError("Unsafe workspace job id")
    path.mkdir(mode=0o700)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)
