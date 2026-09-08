"""Web/control-plane configuration for the adversarial video tool.

Compute-side settings (model locations, quality/attack defaults, media decode
limits, R2 connection settings) moved to ``engine/config.py`` — this module
re-exports them unchanged so existing web/API imports need no changes.
"""

import os
from pathlib import Path

from engine.config import (  # noqa: F401 (re-exported for backward compatibility)
    CLIP_INPUT_SIZE,
    CLIP_MODEL,
    DEFAULT_ALPHA,
    DEFAULT_ATTACK_BATCH_SIZE,
    DEFAULT_AUDIO_INTENSITY,
    DEFAULT_AUDIO_MODE,
    DEFAULT_CLIP_PGD_STEPS,
    DEFAULT_CLIP_PROMPTS,
    DEFAULT_COMPRESSION_ROBUST,
    DEFAULT_EMBEDDING_DIVERSITY,
    DEFAULT_ENSEMBLE_MODELS,
    DEFAULT_EPS,
    DEFAULT_FACE_ATTACK,
    DEFAULT_FACE_FEATURE_WEIGHT,
    DEFAULT_HASH_ATTACK,
    DEFAULT_INFERENCE_BATCH_SIZE,
    DEFAULT_LAMBDA_DIVERSITY,
    DEFAULT_LAMBDA_FACE,
    DEFAULT_LAMBDA_HASH,
    DEFAULT_LAMBDA_NSFW,
    DEFAULT_LAMBDA_OCR,
    DEFAULT_NSFW_ATTACK,
    DEFAULT_NSFW_FEATURE_WEIGHT,
    DEFAULT_OCR_ATTACK,
    DEFAULT_OCR_FEATURE_WEIGHT,
    DEFAULT_PGD_STEPS,
    DEFAULT_UAP_EPOCHS,
    DEFAULT_UAP_SAMPLE_SIZE,
    FACE_INPUT_SIZE,
    JOBS_DIR,
    MAX_DECODED_VIDEO_BYTES,
    MAX_IMAGE_DIMENSION,
    MAX_IMAGE_PIXELS,
    MAX_VIDEO_DURATION_SEC,
    MODELS_DIR,
    NSFW_INPUT_SIZE,
    OCR_INPUT_SIZE,
    PROCESSING_MAX_LONG_SIDE,
    QUALITY_PRESETS,
    R2Settings,
    SUPPORTED_FORMATS,
    YOLO_CONF_THRESHOLD,
    YOLO_INPUT_SIZE,
    YOLO_MODEL,
    get_object_storage_backend,
    get_r2_settings,
)

# Paths
PROJECT_ROOT = Path(__file__).parent.parent
BACKEND_DIR = Path(__file__).parent
UPLOAD_DIR = Path(os.environ.get("ADVERSARIAL_VIDEO_UPLOAD_DIR", BACKEND_DIR / "uploads"))

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

# Video constraints
MAX_VIDEO_SIZE_MB = int(os.environ.get("HIDEVIDEO_MAX_VIDEO_SIZE_MB", "300"))
MAX_IMAGE_SIZE_MB = int(os.environ.get("ADVERSARIAL_VIDEO_MAX_IMAGE_MB", "20"))

USE_DISTRIBUTED_WORKERS = os.environ.get("HIDEVIDEO_DISTRIBUTED_WORKERS", "0") == "1"
MAX_ACTIVE_JOBS_PER_USER = int(os.environ.get("HIDEVIDEO_MAX_ACTIVE_JOBS_PER_USER", "2"))
MAX_PENDING_JOBS_GLOBAL = int(os.environ.get("HIDEVIDEO_MAX_PENDING_JOBS_GLOBAL", "100"))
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

# Storage limits (defense against storage-exhaustion DoS). Override via env.
# Total bytes allowed across uploads + jobs before new uploads are rejected.
MAX_TOTAL_STORAGE_MB = int(os.environ.get("ADVERSARIAL_VIDEO_MAX_STORAGE_MB", "5000"))
# Remove finished jobs (and their uploads) older than this many seconds.
JOB_RETENTION_SEC = int(os.environ.get("ADVERSARIAL_VIDEO_JOB_RETENTION_SEC", "3600"))
# How often the background janitor runs.
CLEANUP_INTERVAL_SEC = int(os.environ.get("ADVERSARIAL_VIDEO_CLEANUP_INTERVAL_SEC", "600"))

# Server
HOST = "0.0.0.0"
PORT = 8000
