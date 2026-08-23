"""Configuration for the adversarial processing engine.

This is the compute-side half of what used to be a single ``backend/config.py``.
It holds only settings the pipeline/attacks/models/storage code actually needs
to run a job: model locations, quality/attack defaults, media limits, and
object-storage connection settings. Web-only concerns (upload quotas, cookie
settings, HTTP host/port, distributed-worker feature flags, retention/janitor
intervals) stay in ``backend/config.py``, which re-exports the names below for
backward compatibility so existing web/API code needs no changes.
"""

import os
from dataclasses import dataclass
from pathlib import Path

# Paths
ENGINE_DIR = Path(__file__).parent
JOBS_DIR = Path(os.environ.get("ADVERSARIAL_VIDEO_JOBS_DIR", ENGINE_DIR / "jobs"))
MODELS_DIR = Path(os.environ.get("ADVERSARIAL_VIDEO_MODEL_DIR", ENGINE_DIR / "model_weights"))

JOBS_DIR.mkdir(parents=True, exist_ok=True)
MODELS_DIR.mkdir(parents=True, exist_ok=True)

# Media constraints used while decoding/validating input.
MAX_VIDEO_DURATION_SEC = int(os.environ.get("HIDEVIDEO_MAX_VIDEO_DURATION_SEC", "600"))
MAX_DECODED_VIDEO_BYTES = int(
    os.environ.get("ADVERSARIAL_VIDEO_MAX_DECODED_BYTES", str(256 * 1024**3))
)
MAX_IMAGE_DIMENSION = int(os.environ.get("ADVERSARIAL_VIDEO_MAX_IMAGE_DIMENSION", "8192"))
MAX_IMAGE_PIXELS = int(os.environ.get("ADVERSARIAL_VIDEO_MAX_IMAGE_PIXELS", "40000000"))
SUPPORTED_FORMATS = {".mp4", ".avi", ".mov", ".mkv"}

# Auto-downscale cap. Videos whose longest side exceeds this are scaled down to
# fit (aspect ratio preserved) BEFORE frames are loaded into memory. This keeps
# very large videos (e.g. 1440x2560) from exhausting RAM and freezing the
# machine, while normal 1080p videos pass through untouched. 1920 = Full HD.
PROCESSING_MAX_LONG_SIDE = int(os.environ.get("ADVERSARIAL_VIDEO_MAX_LONG_SIDE", "1920"))


@dataclass(frozen=True)
class R2Settings:
    endpoint_url: str
    bucket: str
    access_key_id: str
    secret_access_key: str
    region: str = "auto"


def get_r2_settings() -> R2Settings:
    """Load a complete private R2 configuration without leaking secret values."""
    names = (
        "R2_ENDPOINT_URL",
        "R2_BUCKET",
        "R2_ACCESS_KEY_ID",
        "R2_SECRET_ACCESS_KEY",
    )
    values = {name: os.environ.get(name, "").strip() for name in names}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise ValueError(f"Missing required R2 configuration: {', '.join(missing)}")
    return R2Settings(
        endpoint_url=values["R2_ENDPOINT_URL"],
        bucket=values["R2_BUCKET"],
        access_key_id=values["R2_ACCESS_KEY_ID"],
        secret_access_key=values["R2_SECRET_ACCESS_KEY"],
        region=os.environ.get("R2_REGION", "auto").strip() or "auto",
    )


def get_object_storage_backend() -> str:
    """Return the catalog label without leaking invalid environment values."""

    backend = os.environ.get("OBJECT_STORAGE_BACKEND", "r2").strip().lower() or "r2"
    if backend not in {"disk", "s3-local", "r2"}:
        raise ValueError("OBJECT_STORAGE_BACKEND is invalid")
    return backend


# Model settings
YOLO_MODEL = "yolov8n.pt"
CLIP_MODEL = "ViT-B/32"
YOLO_INPUT_SIZE = 640
CLIP_INPUT_SIZE = 224
YOLO_CONF_THRESHOLD = 0.25

# Attack defaults
DEFAULT_EPS = 4 / 255
DEFAULT_ALPHA = 1 / 255
DEFAULT_PGD_STEPS = 10
DEFAULT_CLIP_PGD_STEPS = 20

# UAP defaults
DEFAULT_UAP_SAMPLE_SIZE = 15
DEFAULT_UAP_EPOCHS = 3

# Quality presets
QUALITY_PRESETS = {
    "preview": {
        "method": "fgsm",
        "keyframe_interval": 30,
        "pgd_steps": 1,
    },
    "fast": {
        "method": "fgsm",
        "keyframe_interval": 5,
        "pgd_steps": 1,
    },
    "standard": {
        "method": "pgd",
        "keyframe_interval": 5,
        "pgd_steps": 10,
    },
    "high": {
        "method": "pgd",
        "keyframe_interval": 1,
        "pgd_steps": 20,
    },
    "vps_cpu": {
        "method": "pgd",
        "keyframe_interval": 1,
        "pgd_steps": 1,
        "uap_mode": True,
        "uap_sample_size": 15,
        "uap_epochs": 3,
    },
}

# Ensemble defaults
DEFAULT_ENSEMBLE_MODELS = ["yolov8n", "ViT-B/32", "resnet50"]

# Audio perturbation defaults
DEFAULT_AUDIO_INTENSITY = 0.5
DEFAULT_AUDIO_MODE = "combined"

# Robustness defaults
DEFAULT_COMPRESSION_ROBUST = False
DEFAULT_HASH_ATTACK = False
DEFAULT_LAMBDA_HASH = 0.3
DEFAULT_EMBEDDING_DIVERSITY = False
DEFAULT_LAMBDA_DIVERSITY = 0.3

# NSFW attack defaults
DEFAULT_NSFW_ATTACK = False
DEFAULT_LAMBDA_NSFW = 0.4
DEFAULT_NSFW_FEATURE_WEIGHT = 0.5
NSFW_INPUT_SIZE = 224

# OCR attack defaults
DEFAULT_OCR_ATTACK = False
DEFAULT_LAMBDA_OCR = 0.3
DEFAULT_OCR_FEATURE_WEIGHT = 0.5
OCR_INPUT_SIZE = 640

# Face attack defaults
DEFAULT_FACE_ATTACK = False
DEFAULT_LAMBDA_FACE = 0.3
DEFAULT_FACE_FEATURE_WEIGHT = 0.5
FACE_INPUT_SIZE = 112

# Batch sizes (will be auto-tuned at runtime)
DEFAULT_INFERENCE_BATCH_SIZE = 16
DEFAULT_ATTACK_BATCH_SIZE = 8

# CLIP default text prompts for classification
DEFAULT_CLIP_PROMPTS = [
    "a person talking",
    "a person dancing",
    "a person singing",
    "a person walking",
    "a person sitting",
    "a car driving",
    "a dog running",
    "a cat sleeping",
    "an empty room",
    "a beautiful landscape",
    "a person swimming",
    "a dolphin swimming",
    "food on a table",
    "a person exercising",
    "a person cooking",
]
