"""Coarse, privacy-preserving local execution capabilities."""

import os
import shutil
import tempfile
from pathlib import Path


def _floor_class(value, classes):
    value = max(0, int(value or 0))
    eligible = [candidate for candidate in classes if candidate <= value]
    return max(eligible) if eligible else 0


def build_capability_report(
    *, client_type, cpu_count, memory_gib, disk_gib, accelerator,
    vram_gib, ffmpeg, encoders, models,
):
    return {
        "schema_version": 1,
        "client_type": "desktop" if client_type == "desktop" else "web",
        "cpu_class": _floor_class(cpu_count, (2, 4, 8, 16, 32, 64)),
        "memory_class_gib": _floor_class(memory_gib, (2, 4, 8, 16, 32, 64, 128)),
        "disk_class_gib": _floor_class(disk_gib, (2, 4, 8, 16, 32, 64, 128, 256, 512)),
        "accelerator": accelerator if accelerator in {"cuda", "mps", "directml", "cpu"} else "unknown",
        "vram_class_gib": _floor_class(vram_gib, (2, 4, 6, 8, 12, 16, 24, 48, 80)),
        "ffmpeg": bool(ffmpeg),
        "encoders": sorted(set(encoders or []))[:32],
        "models": sorted(set(models or []))[:64],
    }


def collect_capability_report(client_type=None):
    client_type = client_type or (
        "desktop" if os.environ.get("HIDEVIDEO_DESKTOP_USER_JSON") else "web"
    )
    cpu_count = os.cpu_count() or 1
    try:
        page_size = os.sysconf("SC_PAGE_SIZE")
        pages = os.sysconf("SC_PHYS_PAGES")
        memory_gib = page_size * pages / (1024 ** 3)
    except (AttributeError, OSError, ValueError):
        memory_gib = 0
    try:
        data_root = Path(
            os.environ.get("ADVERSARIAL_VIDEO_DATA_DIR") or tempfile.gettempdir()
        )
        disk_gib = shutil.disk_usage(data_root).free / (1024 ** 3)
    except OSError:
        disk_gib = 0

    accelerator = "cpu"
    vram_gib = 0
    try:
        import torch
        if torch.cuda.is_available():
            accelerator = "cuda"
            vram_gib = torch.cuda.get_device_properties(0).total_memory / (1024 ** 3)
        elif getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            accelerator = "mps"
    except Exception:
        pass

    models = []
    model_root = Path(os.environ.get("ADVERSARIAL_VIDEO_MODEL_DIR", "models"))
    if model_root.is_dir():
        for path in model_root.iterdir():
            name = path.name.lower()
            if "whisper" in name:
                models.append("whisper:tiny")
            if "yolo" in name:
                models.append("yolo:v8n")
            if "clip" in name:
                models.append("clip:vit-b-32")

    return build_capability_report(
        client_type=client_type, cpu_count=cpu_count, memory_gib=memory_gib,
        disk_gib=disk_gib, accelerator=accelerator, vram_gib=vram_gib,
        ffmpeg=bool(shutil.which("ffmpeg")), encoders=[], models=models,
    )
