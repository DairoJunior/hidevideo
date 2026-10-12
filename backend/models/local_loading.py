"""Context-local artifact-only model loading for the complete HV2/HV7 call tree."""

from contextvars import ContextVar
from functools import wraps
from pathlib import Path
from urllib.parse import urlsplit

from backend.models.errors import ModelCapabilityUnavailable

_local_only = ContextVar("hv2_hv7_local_models_only", default=False)


def local_models_only() -> bool:
    return _local_only.get()


def artifact_only_video_pipeline(function):
    @wraps(function)
    def run(job, *args, **kwargs):
        if job.config.get("hide_mode") not in {"hide_video_2", "hide_video_7"}:
            return function(job, *args, **kwargs)
        token = _local_only.set(True)
        try:
            return function(job, *args, **kwargs)
        finally:
            _local_only.reset(token)
    return run


def _require_file(paths, capability):
    try:
        for path in paths:
            if path.is_file():
                return path.resolve()
    except OSError:
        pass
    raise ModelCapabilityUnavailable((capability,)) from None


def local_yolo_weight(filename):
    import os
    from backend.config import MODELS_DIR

    root = Path(os.environ.get("ADVERSARIAL_VIDEO_MODEL_DIR") or MODELS_DIR)
    paths = [root / "yolo" / filename, root / filename]
    if not os.environ.get("ADVERSARIAL_VIDEO_MODEL_DIR"):
        paths.insert(0, Path(filename))
    return _require_file(paths, "yolo_classifier")


def local_clip_weight(name):
    import os
    from backend.config import MODELS_DIR
    from backend.core.model_paths import clip_download_root

    filename = name.replace("/", "-") + ".pt"
    root = Path(os.environ.get("ADVERSARIAL_VIDEO_MODEL_DIR") or MODELS_DIR)
    return _require_file((
        clip_download_root() / filename, root / "clip" / filename,
        root / filename,
    ), "clip_classifier")


def local_torchvision_weight(weights):
    from backend.core.model_paths import torchvision_cache_root

    filename = Path(urlsplit(weights.url).path).name
    return _require_file((
        torchvision_cache_root() / "hub" / "checkpoints" / filename,
    ), "vision_ensemble_processor")
