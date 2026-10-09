"""Global configuration for the adversarial video tool."""

import os
from dataclasses import dataclass
from pathlib import Path

# Paths
PROJECT_ROOT = Path(__file__).parent.parent
BACKEND_DIR = Path(__file__).parent
UPLOAD_DIR = Path(os.environ.get("ADVERSARIAL_VIDEO_UPLOAD_DIR", BACKEND_DIR / "uploads"))
JOBS_DIR = Path(os.environ.get("ADVERSARIAL_VIDEO_JOBS_DIR", BACKEND_DIR / "jobs"))
MODELS_DIR = Path(os.environ.get("ADVERSARIAL_VIDEO_MODEL_DIR", BACKEND_DIR / "model_weights"))

# Ensure directories exist
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
JOBS_DIR.mkdir(parents=True, exist_ok=True)
MODELS_DIR.mkdir(parents=True, exist_ok=True)

# Video constraints
MAX_VIDEO_DURATION_SEC = int(os.environ.get("HIDEVIDEO_MAX_VIDEO_DURATION_SEC", "600"))
MAX_VIDEO_SIZE_MB = int(os.environ.get("HIDEVIDEO_MAX_VIDEO_SIZE_MB", "300"))
# Portrait Full HD at 60 fps for the complete ten-minute public limit represents
# about 208.6 GiB of cumulative decoded frame data. This is a workload ceiling,
# not a request to hold all frames in RAM; processing paths consume frames in
# bounded batches. Keep headroom while still rejecting unusually costly streams.
MAX_DECODED_VIDEO_BYTES = int(
    os.environ.get("ADVERSARIAL_VIDEO_MAX_DECODED_BYTES", str(256 * 1024**3))
)
MAX_IMAGE_SIZE_MB = int(os.environ.get("ADVERSARIAL_VIDEO_MAX_IMAGE_MB", "20"))
MAX_IMAGE_DIMENSION = int(os.environ.get("ADVERSARIAL_VIDEO_MAX_IMAGE_DIMENSION", "8192"))
MAX_IMAGE_PIXELS = int(os.environ.get("ADVERSARIAL_VIDEO_MAX_IMAGE_PIXELS", "40000000"))
SUPPORTED_FORMATS = {".mp4", ".avi", ".mov", ".mkv"}
SUPPORTED_AUDIO_FORMATS = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg"}

# Auto-downscale cap. Videos whose longest side exceeds this are scaled down to
# fit (aspect ratio preserved) BEFORE frames are loaded into memory. This keeps
# very large videos (e.g. 1440x2560) from exhausting RAM and freezing the
# machine, while normal 1080p videos pass through untouched. 1920 = Full HD.
PROCESSING_MAX_LONG_SIDE = int(os.environ.get("ADVERSARIAL_VIDEO_MAX_LONG_SIDE", "1920"))
USE_DISTRIBUTED_WORKERS = os.environ.get("HIDEVIDEO_DISTRIBUTED_WORKERS", "0") == "1"
MAX_ACTIVE_JOBS_PER_USER = int(os.environ.get("HIDEVIDEO_MAX_ACTIVE_JOBS_PER_USER", "2"))
MAX_PENDING_JOBS_GLOBAL = int(os.environ.get("HIDEVIDEO_MAX_PENDING_JOBS_GLOBAL", "100"))
# An active job without a live worker lease must not block the same upload
# forever after a worker/VPS/network failure. Pending jobs are only reclaimed
# after this grace period so a normal queue retry is not interrupted.
JOB_STALE_PENDING_SEC = int(
    os.environ.get("HIDEVIDEO_JOB_STALE_PENDING_SEC", str(30 * 60))
)
MAX_INCOMPLETE_UPLOADS_PER_USER = int(
    os.environ.get("HIDEVIDEO_MAX_INCOMPLETE_UPLOADS_PER_USER", "3")
)
MULTIPART_PART_SIZE_BYTES = int(
    os.environ.get("HIDEVIDEO_MULTIPART_PART_BYTES", str(16 * 1024**2))
)
MULTIPART_URL_TTL_SEC = int(os.environ.get("HIDEVIDEO_MULTIPART_URL_TTL_SEC", "1800"))
MULTIPART_MAX_ACTIVE_FILES_PER_USER = int(
    os.environ.get("HIDEVIDEO_MULTIPART_ACTIVE_FILES", "2")
)
MULTIPART_MAX_ACTIVE_PARTS_PER_USER = int(
    os.environ.get("HIDEVIDEO_MULTIPART_ACTIVE_PARTS", "8")
)
MULTIPART_MAX_CONCURRENT_VALIDATIONS = int(
    os.environ.get("HIDEVIDEO_MULTIPART_VALIDATIONS", "2")
)
DIRECT_R2_UPLOAD_ENABLED = os.environ.get("HIDEVIDEO_DIRECT_R2_UPLOAD", "0") == "1"
DESKTOP_PAIRING_ENABLED = os.environ.get("HIDEVIDEO_DESKTOP_PAIRING", "0") == "1"

# Optional production anti-bot verification. The secret is read by the auth
# adapter at request time and is never exposed to frontend code or logs.
TURNSTILE_SITE_KEY = os.environ.get("TURNSTILE_SITE_KEY", "").strip()
TURNSTILE_SECRET_KEY = os.environ.get("TURNSTILE_SECRET_KEY", "").strip()
TURNSTILE_REQUIRED = os.environ.get("TURNSTILE_REQUIRED", "0") == "1"

# Storage limits (defense against storage-exhaustion DoS). Override via env.
# Total bytes allowed across uploads + jobs before new uploads are rejected.
MAX_TOTAL_STORAGE_MB = int(os.environ.get("ADVERSARIAL_VIDEO_MAX_STORAGE_MB", "5000"))
# Remove finished jobs (and their uploads) older than this many seconds.
JOB_RETENTION_SEC = int(os.environ.get("ADVERSARIAL_VIDEO_JOB_RETENTION_SEC", "3600"))
# How often the background janitor runs.
CLEANUP_INTERVAL_SEC = int(os.environ.get("ADVERSARIAL_VIDEO_CLEANUP_INTERVAL_SEC", "600"))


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

# Server
HOST = "0.0.0.0"
PORT = 8000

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
