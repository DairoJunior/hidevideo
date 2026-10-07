"""Bounded per-job temporary workspaces."""

import tempfile
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def job_workspace(root: Path, job_id: str):
    base = Path(root).resolve()
    base.mkdir(parents=True, exist_ok=True)
    path = (base / job_id).resolve()
    if path.parent != base:
        raise ValueError("Unsafe workspace job id")
    # Keep the job id as the leaf directory (Job.job_dir relies on it), while
    # isolating each claim from crash leftovers and other concurrent attempts.
    with tempfile.TemporaryDirectory(prefix="attempt-", dir=base) as attempt:
        path = Path(attempt) / job_id
        path.mkdir(mode=0o700)
        yield path
