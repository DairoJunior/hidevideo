"""Resolve read-only application resources and writable user data paths."""

import os
import platform
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RuntimePaths:
    resource_root: Path
    data_root: Path
    upload_dir: Path
    jobs_dir: Path
    logs_dir: Path
    model_root: Path


def resource_root() -> Path:
    override = os.environ.get("ADVERSARIAL_VIDEO_RESOURCE_DIR")
    if override:
        return Path(override).expanduser().resolve()
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        return Path(bundled).resolve()
    return Path(__file__).resolve().parent.parent


def default_data_root() -> Path:
    override = os.environ.get("ADVERSARIAL_VIDEO_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    if platform.system() == "Windows":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return base / "Hide Ads"
    if platform.system() == "Darwin":
        return Path.home() / "Library" / "Application Support" / "Hide Ads"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "hide-ads"


def frontend_root() -> Path:
    return resource_root() / "frontend"


def configure_runtime() -> RuntimePaths:
    resources = resource_root()
    data = default_data_root()
    first_run_models = os.environ.get("ADVERSARIAL_VIDEO_MODEL_MODE") == "first-run"
    paths = RuntimePaths(
        resource_root=resources,
        data_root=data,
        upload_dir=data / "uploads",
        jobs_dir=data / "jobs",
        logs_dir=data / "logs",
        model_root=(data / "models") if first_run_models else (resources / "models"),
    )
    for directory in (
        paths.data_root,
        paths.upload_dir,
        paths.jobs_dir,
        paths.logs_dir,
        paths.model_root,
    ):
        directory.mkdir(parents=True, exist_ok=True)

    os.environ["ADVERSARIAL_VIDEO_RESOURCE_DIR"] = str(paths.resource_root)
    os.environ["ADVERSARIAL_VIDEO_DATA_DIR"] = str(paths.data_root)
    os.environ["ADVERSARIAL_VIDEO_UPLOAD_DIR"] = str(paths.upload_dir)
    os.environ["ADVERSARIAL_VIDEO_JOBS_DIR"] = str(paths.jobs_dir)
    os.environ["ADVERSARIAL_VIDEO_MODEL_DIR"] = str(paths.model_root)
    from backend.core.model_paths import configure_model_environment

    configure_model_environment()
    return paths
