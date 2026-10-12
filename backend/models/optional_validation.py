"""Non-blocking, explicit validation reports for completed media."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Callable

from backend.models.capability_catalog import CAPABILITIES
from backend.models.capability_runtime import inspect_local_capabilities


logger = logging.getLogger(__name__)


def _default_model_root() -> Path:
    from backend.config import MODELS_DIR

    configured = (
        os.environ.get("HIDEVIDEO_FACE_VALIDATOR_ROOT")
        or os.environ.get("ADVERSARIAL_VIDEO_MODEL_DIR")
    )
    if configured:
        return Path(configured)
    local_cache = Path.home() / ".cache" / "hidevideo"
    local_model = local_cache / "insightface" / "antelopev2"
    if all((local_model / filename).is_file() for filename in (
        "glintr100.onnx", "scrfd_10g_bnkps.onnx",
    )):
        return local_cache
    return Path(MODELS_DIR)


def _device_class() -> str:
    try:
        from backend.core.device import get_device

        return "gpu" if str(get_device()).split(":", 1)[0] in {"cuda", "mps"} else "cpu"
    except Exception:
        return "cpu"


def run_optional_model_validation(
    config: dict,
    source_path: str | Path,
    output_path: str | Path,
    *,
    model_root: str | Path | None = None,
    device_class: str | None = None,
    validate_face: Callable | None = None,
) -> dict:
    capability = CAPABILITIES["face_validator"]
    base = {"model_id": capability.model_id}
    requested = bool(config.get("face_attack", False) or config.get("face_validation", False))
    if not requested:
        return {"face_validator": {
            "status": "skipped", "reason": "not_requested", **base,
        }}
    root = Path(model_root) if model_root is not None else _default_model_root()
    status = inspect_local_capabilities(root, device_class or _device_class())["face_validator"]
    if status.state != "ready":
        return {"face_validator": {
            "status": "skipped", "reason": status.reason or status.state, **base,
        }}
    try:
        if validate_face is None:
            from backend.models.face_validator import validate_face_video

            validate_face = validate_face_video
        metrics = validate_face(
            source_path,
            output_path,
            model_root=root,
            sample_count=int(config.get("face_validation_samples", 8)),
        )
        return {"face_validator": {
            "status": "completed", "reason": "", **base, **metrics,
        }}
    except Exception as error:
        logger.exception("Optional face validation failed")
        reason = (
            "no_sampled_frames"
            if isinstance(error, ValueError)
            and str(error) == "face_validator_no_sampled_frames"
            else "inference_failed"
        )
        return {"face_validator": {
            "status": "failed",
            "reason": reason,
            **base,
            "error_type": type(error).__name__[:64],
        }}


def attach_optional_model_validation(
    results: dict,
    *,
    config: dict,
    source_path: str | Path | None,
    model_root: str | Path | None = None,
) -> dict:
    output_path = results.get("output_video")
    requested = bool(config.get("face_attack", False) or config.get("face_validation", False))
    if requested and source_path is None:
        validation = {
            "face_validator": {
                "status": "skipped",
                "reason": "source_missing",
                "model_id": CAPABILITIES["face_validator"].model_id,
            }
        }
    elif not output_path:
        validation = {
            "face_validator": {
                "status": "skipped",
                "reason": "output_missing",
                "model_id": CAPABILITIES["face_validator"].model_id,
            }
        }
    else:
        validation = run_optional_model_validation(
            config,
            source_path or output_path,
            output_path,
            model_root=model_root,
        )
    return {**results, "model_validation": validation}
