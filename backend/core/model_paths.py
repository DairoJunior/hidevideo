"""Paths for model assets in development and fully offline packages."""

import os
from pathlib import Path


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
