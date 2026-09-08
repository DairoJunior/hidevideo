"""Declarative Runpod topology consumed by deployment tooling and tests."""

RUNTIME_ENV = [
    "R2_ENDPOINT_URL", "R2_BUCKET", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY",
    "HIDEVIDEO_API_BASE_URL", "HIDEVIDEO_INTERNAL_API_TOKEN", "HIDEVIDEO_MODEL_RELEASE",
]

GPU_TYPES = [
    "NVIDIA GeForce RTX 4090", "NVIDIA RTX A5000",
    "NVIDIA GeForce RTX 3090", "NVIDIA L4",
]

DEPLOYMENTS = [
    {"target": "cpu", "name": "hidevideo-process-cpu", "profile": "cpu", "max_workers": 8, "timeout_ms": 600000, "idle_seconds": 10, "volume": "cpu"},
    {"target": "validate", "name": "hidevideo-validate-upload", "profile": "cpu", "max_workers": 8, "timeout_ms": 300000, "idle_seconds": 30, "volume": None},
    {"target": "media-cpu", "name": "hidevideo-media-cpu", "profile": "cpu", "max_workers": 8, "timeout_ms": 900000, "idle_seconds": 30, "volume": None},
    {"target": "media-cuda", "name": "hidevideo-media-cuda", "profile": "cuda", "max_workers": 1, "timeout_ms": 300000, "idle_seconds": 10, "volume": "cuda"},
    {"target": "cuda", "name": "hidevideo-process-cuda", "profile": "cuda", "max_workers": 3, "timeout_ms": 1800000, "idle_seconds": 10, "volume": "cuda"},
    {"target": "whisper", "name": "hidevideo-process-whisper", "profile": "whisper", "max_workers": 1, "timeout_ms": 1800000, "idle_seconds": 10, "volume": "whisper"},
]

VOLUMES = {
    "cpu": "hidevideo-models-cpu",
    "cuda": "hidevideo-models-cuda",
    "whisper": "hidevideo-models-whisper",
}

DATACENTER = "US-GA-2"
VOLUME_SIZE_GB = 20
VOLUME_MOUNT_PATH = "/runpod-volume"
REGISTRY = "ghcr.io/dairojunior"
