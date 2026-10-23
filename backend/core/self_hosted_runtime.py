"""Readiness checks for the embedded, disk-backed processing runtime."""

from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SelfHostedReadiness:
    ready: bool
    reason: str
    backend: str = "embedded"
    storage: str = "disk"


def _executable(value: str) -> bool:
    if not value:
        return False
    resolved = shutil.which(value) or value
    path = Path(resolved)
    return path.is_file() and os.access(path, os.X_OK)


def _writable_directory(path: str | Path) -> bool:
    directory = Path(path)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        if not directory.is_dir():
            return False
        with tempfile.NamedTemporaryFile(prefix=".hidevideo-ready-", dir=directory):
            pass
        return True
    except OSError:
        return False


def check_self_hosted_runtime(
    *, upload_dir: str | Path, jobs_dir: str | Path,
    ffmpeg_path: str, ffprobe_path: str, executor_ready: bool,
) -> SelfHostedReadiness:
    """Return a bounded readiness result after probing every local dependency."""

    if not _executable(ffmpeg_path):
        return SelfHostedReadiness(False, "ffmpeg_unavailable")
    if not _executable(ffprobe_path):
        return SelfHostedReadiness(False, "ffprobe_unavailable")
    if not _writable_directory(upload_dir):
        return SelfHostedReadiness(False, "upload_directory_unavailable")
    if not _writable_directory(jobs_dir):
        return SelfHostedReadiness(False, "jobs_directory_unavailable")
    if not executor_ready:
        return SelfHostedReadiness(False, "embedded_executor_unavailable")
    return SelfHostedReadiness(True, "ready")


def self_hosted_readiness() -> SelfHostedReadiness:
    """Inspect the configured runtime without starting work or exposing paths."""

    from backend.config import JOBS_DIR, UPLOAD_DIR
    from backend.core.ffmpeg_path import get_ffmpeg, get_ffprobe

    try:
        from backend.api import routes_process
        executor_ready = (
            routes_process._pipeline_executor is not None
            and not routes_process._pipeline_shutdown_event.is_set()
        )
    except Exception:
        executor_ready = False
    return check_self_hosted_runtime(
        upload_dir=UPLOAD_DIR,
        jobs_dir=JOBS_DIR,
        ffmpeg_path=get_ffmpeg(),
        ffprobe_path=get_ffprobe(),
        executor_ready=executor_ready,
    )
