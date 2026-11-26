"""Paths for model assets in development and fully offline packages."""

from __future__ import annotations

import os
from pathlib import Path


def offline_required() -> bool:
    return os.environ.get("MODEL_OFFLINE_REQUIRED", "").strip().lower() in {"1", "true", "yes", "on"}


def assert_offline_artifact(path: str | Path, model_key: str) -> Path:
    artifact = Path(path)
    if offline_required() and not artifact.is_file():
        raise FileNotFoundError(f"model_artifact_missing:{model_key}")
    return artifact


def model_cache_root() -> Path:
    configured = os.environ.get("ADVERSARIAL_VIDEO_MODEL_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    return Path.home() / ".cache"


def whisper_download_root() -> Path:
    configured = os.environ.get("ADVERSARIAL_VIDEO_MODEL_DIR")
    if configured:
        return model_cache_root() / "whisper"
    return Path.home() / ".cache" / "whisper"


def clip_download_root() -> Path:
    configured = os.environ.get("ADVERSARIAL_VIDEO_MODEL_DIR")
    if configured:
        return model_cache_root() / "clip"
    return Path.home() / ".cache" / "clip"


def torchvision_cache_root() -> Path:
    configured = os.environ.get("ADVERSARIAL_VIDEO_MODEL_DIR")
    if configured:
        return model_cache_root() / "torch"
    return Path(os.environ.get("TORCH_HOME", Path.home() / ".cache" / "torch"))


def resolve_yolo_weight(filename: str) -> Path:
    configured = os.environ.get("ADVERSARIAL_VIDEO_MODEL_DIR")
    if configured:
        packaged = model_cache_root() / "yolo" / filename
        # A configured model directory is an explicit local-runtime contract.
        # Returning a missing path here lets Ultralytics attempt a network
        # download later, which is both surprising and impossible to report
        # honestly as a ready local capability.
        if not packaged.is_file():
            raise FileNotFoundError(f"model_artifact_missing:{filename}")
        return packaged
    local = Path(filename)
    if local.is_file():
        return local.resolve()
    return local


def configure_model_environment() -> None:
    if os.environ.get("ADVERSARIAL_VIDEO_MODEL_DIR"):
        for directory in (
            model_cache_root() / "yolo",
            whisper_download_root(),
            clip_download_root(),
            torchvision_cache_root(),
        ):
            directory.mkdir(parents=True, exist_ok=True)
        os.environ["TORCH_HOME"] = str(torchvision_cache_root())
        if offline_required():
            os.environ["HF_HUB_OFFLINE"] = "1"
            os.environ["TRANSFORMERS_OFFLINE"] = "1"
