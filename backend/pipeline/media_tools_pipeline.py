"""Standalone metadata and visual-noise processing without model attacks."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Callable, Dict

import cv2

from backend.core.image_metadata import process_image_metadata
from backend.core.job_manager import Job, job_manager
from backend.core.metadata_cleaner import (
    metadata_processing_report,
    metadata_processing_succeeded,
    process_metadata,
)
from backend.core.visual_noise import visual_noise_from_config
from backend.core.video_io import get_video_info
from backend.pipeline.video_reconstructor import reconstruct_streaming


def _process_image(job: Job, source: str, config: dict, progress: Callable) -> Dict[str, Any]:
    progress(10, "Lendo imagem...")
    image = cv2.imread(source, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Não foi possível decodificar a imagem")

    message = (
        "Aplicando ruído visual..."
        if config.get("visual_noise_enabled", False)
        else "Preservando pixels..."
    )
    progress(35, message)
    output_image = visual_noise_from_config(image, config)
    output_path = str(job.output_image_path)
    if not cv2.imwrite(output_path, output_image):
        raise OSError(f"Não foi possível salvar a imagem: {output_path}")

    metadata_result: Dict[str, Any] = {"enabled": False, "success": True}
    if config.get("metadata_clean", True):
        mode = config.get("metadata_mode", "strip")
        progress(80, "Processando metadados...")
        metadata_path = output_path + ".metadata.png"
        try:
            success = process_image_metadata(
                output_path,
                metadata_path,
                mode=mode,
                seed=config.get("metadata_seed"),
                include_location=config.get("metadata_include_location", False),
            )
            if not success:
                raise RuntimeError("Falha ao processar metadados da imagem")
            shutil.move(metadata_path, output_path)
            metadata_result = {
                "enabled": True,
                **metadata_processing_report(success, mode),
            }
        finally:
            Path(metadata_path).unlink(missing_ok=True)

    return {
        "hide_mode": "media_tools",
        "media_kind": "image",
        "is_image": True,
        "model_processing": False,
        "visual_noise": {
            "enabled": bool(config.get("visual_noise_enabled", False)),
            "type": config.get("visual_noise_type", "gaussian"),
            "intensity": config.get("visual_noise_intensity", 0.5),
        },
        "metadata": metadata_result,
        "image_info": {"width": int(image.shape[1]), "height": int(image.shape[0])},
        "output_image": output_path,
        "output_path": output_path,
    }


def _process_video(job: Job, source: str, config: dict, progress: Callable) -> Dict[str, Any]:
    output_path = str(job.output_video_path)
    info = get_video_info(source)
    if not info.get("fps") or not info.get("duration_sec"):
        raise ValueError("Não foi possível decodificar o vídeo")

    if config.get("visual_noise_enabled", False):
        progress(10, "Aplicando ruído visual em streaming...")
        reconstruct_streaming(
            video_path=source,
            output_path=output_path,
            fps=info["fps"],
            apply_fn=lambda frame: visual_noise_from_config(frame, config),
            original_video_path=source,
            progress_callback=progress,
            progress_base=10,
            progress_range=65,
        )
    else:
        progress(35, "Copiando mídia sem alterar os pixels...")
        shutil.copy2(source, output_path)

    metadata_result: Dict[str, Any] = {"enabled": False, "success": True}
    if config.get("metadata_clean", True):
        mode = config.get("metadata_mode", "strip")
        progress(80, "Processando metadados...")
        metadata_path = output_path + ".metadata.mp4"
        try:
            evidence = process_metadata(
                output_path,
                metadata_path,
                mode=mode,
                seed=config.get("metadata_seed"),
                include_location=config.get("metadata_include_location", False),
            )
            if not metadata_processing_succeeded(evidence):
                raise RuntimeError("Falha ao processar metadados do vídeo")
            shutil.move(metadata_path, output_path)
            metadata_result = {
                "enabled": True,
                **metadata_processing_report(evidence, mode),
            }
        finally:
            Path(metadata_path).unlink(missing_ok=True)

    return {
        "hide_mode": "media_tools",
        "media_kind": "video",
        "is_image": False,
        "model_processing": False,
        "visual_noise": {
            "enabled": bool(config.get("visual_noise_enabled", False)),
            "type": config.get("visual_noise_type", "gaussian"),
            "intensity": config.get("visual_noise_intensity", 0.5),
        },
        "metadata": metadata_result,
        "video_info": info,
        "output_video": output_path,
        "output_path": output_path,
    }


def run_media_tools_pipeline(
    job: Job,
    source: str,
    progress: Callable,
    manage_job_lifecycle: bool = True,
) -> Dict[str, Any]:
    """Apply only the selected metadata and pixel-noise operations."""
    config = job.config
    media_kind = config.get("media_kind")
    if media_kind not in {"image", "video"}:
        suffix = Path(source).suffix.lower()
        media_kind = "image" if suffix in {".jpg", ".jpeg", ".png"} else "video"

    result = (
        _process_image(job, source, config, progress)
        if media_kind == "image"
        else _process_video(job, source, config, progress)
    )
    progress(100, "Concluído")
    if manage_job_lifecycle:
        job_manager.mark_completed(job.job_id, result)
    return result
