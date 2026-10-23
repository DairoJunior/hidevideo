"""Pipeline orchestrator: coordinates the full 5-stage processing pipeline."""

import logging
import shutil
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import cv2
import numpy as np

from backend.config import QUALITY_PRESETS, DEFAULT_CLIP_PROMPTS, PROCESSING_MAX_LONG_SIDE
from backend.core.video_io import extract_frames, get_video_info
from backend.core.visual_noise import visual_noise_from_config
from backend.core.image_metadata import process_image_metadata
from backend.core.metadata_cleaner import (
    metadata_processing_report,
    metadata_processing_succeeded,
    process_metadata,
)
from backend.core.job_manager import job_manager, Job
from backend.core.ffmpeg_encoder import encoder_metadata, gpu_acceleration_enabled
from backend.models.local_loading import artifact_only_video_pipeline
from backend.models.optional_validation import attach_optional_model_validation
from backend.pipeline.classifier import classify_frames, format_classification_summary
from backend.pipeline.perturbation_engine import create_attack, perturb_frames_batch
from backend.pipeline.video_reconstructor import reconstruct_from_frames, reconstruct_streaming
from backend.pipeline.hv2_delivery import reconstruct_hv2_streaming, validate_hv2_delivery
from backend.pipeline.hv5_pipeline import run_hv5_pipeline as _run_hv5_pipeline
from backend.pipeline.hv6_pipeline import run_hv6_pipeline as _run_hv6_pipeline
from backend.pipeline.hv7_pipeline import complete_hv7_job, normalize_hv7_visual_audio
from backend.pipeline.media_tools_pipeline import run_media_tools_pipeline as _run_media_tools_pipeline
from backend.video_variations.pipeline import attach_delivery_status, run_hv2_variations

logger = logging.getLogger(__name__)


_PUBLIC_IMAGE_PROFILES = {
    "fast": {
        "method": "fgsm", "quality": "fast", "steps": 1,
        "eps": 4 / 255, "alpha": 1 / 255,
    },
    "strong": {
        "method": "pgd", "quality": "high", "steps": 20,
        "eps": 8 / 255, "alpha": 1 / 255,
    },
}


def apply_public_image_profile(config: dict) -> dict:
    """Resolve a public outcome into server-owned image attack parameters."""
    hide_mode = config.get("hide_mode")
    if hide_mode not in {"hide_image_1", "hide_image_2"}:
        raise ValueError("invalid image mode")
    profile = str(config.get("image_profile", "strong"))
    if profile not in _PUBLIC_IMAGE_PROFILES:
        raise ValueError("invalid image profile")

    resolved = {**config, **_PUBLIC_IMAGE_PROFILES[profile]}
    resolved["image_profile"] = profile
    resolved["target_model"] = "both"
    resolved["metadata_clean"] = False
    resolved.update({
        "yolo_mode": "suppress",
        "yolo_target_class": None,
        "clip_target_text": "an empty room",
        "clip_original_text": None,
        "face_mode": "disrupt",
        "face_reference_id": None,
        "face_ensemble": False,
        "face_freq_attack": False,
        "face_makeup_attack": False,
    })
    if hide_mode == "hide_image_1":
        resolved.update({
            "lambda_yolo": 0.5,
            "lambda_clip": 0.5,
            "face_attack": False,
            "ocr_attack": False,
            "nsfw_attack": False,
            "hash_attack": False,
        })
    else:
        resolved.update({
            "lambda_yolo": 0.0,
            "lambda_clip": 0.0,
            "face_attack": True,
            "ocr_attack": True,
            "nsfw_attack": True,
            "hash_attack": True,
            "lambda_face": 0.5,
            "face_feature_weight": 0.5,
            "lambda_ocr": 0.5,
            "ocr_feature_weight": 0.5,
            "lambda_nsfw": 0.4,
            "nsfw_feature_weight": 0.5,
            "lambda_hash": 0.3,
        })
    return resolved


def build_image_attack_config(config: dict) -> dict:
    """Build the exact attack configuration consumed by the image pipeline."""
    hide_mode = config.get("hide_mode", "hide_image_1")
    quality = config.get("quality", "standard")
    preset = QUALITY_PRESETS.get(quality, QUALITY_PRESETS["standard"])
    method = config.get("method", preset["method"])
    steps = config.get("steps", preset["pgd_steps"])
    attack_config = {
        "hide_mode": "hide_video_1",
        "target_model": "both",
        "method": method,
        "eps": config.get("eps", 4 / 255),
        "alpha": config.get("alpha", 1 / 255),
        "steps": steps,
        "yolo_mode": config.get("yolo_mode", "suppress"),
        "yolo_target_class": config.get("yolo_target_class"),
        "clip_target_text": config.get("clip_target_text", "an empty room"),
        "clip_original_text": config.get("clip_original_text"),
        "lambda_yolo": config.get("lambda_yolo", 0.5),
        "lambda_clip": config.get("lambda_clip", 0.5),
        "_original_hide_mode": hide_mode,
    }
    if hide_mode == "hide_image_2":
        attack_config.update({
            "lambda_yolo": 0.0,
            "lambda_clip": 0.0,
            "face_attack": config.get("face_attack", True),
            "lambda_face": config.get("lambda_face", 0.5),
            "face_feature_weight": config.get("face_feature_weight", 0.5),
            "face_mode": config.get("face_mode", "disrupt"),
            "face_reference_id": config.get("face_reference_id"),
            "face_ensemble": config.get("face_ensemble", False),
            "face_freq_attack": config.get("face_freq_attack", False),
            "face_makeup_attack": config.get("face_makeup_attack", False),
            "ocr_attack": config.get("ocr_attack", True),
            "lambda_ocr": config.get("lambda_ocr", 0.5),
            "ocr_feature_weight": config.get("ocr_feature_weight", 0.5),
            "nsfw_attack": config.get("nsfw_attack", True),
            "lambda_nsfw": config.get("lambda_nsfw", 0.4),
            "nsfw_feature_weight": config.get("nsfw_feature_weight", 0.5),
            "hash_attack": config.get("hash_attack", True),
            "lambda_hash": config.get("lambda_hash", 0.3),
            "steps": config.get("steps", max(steps, 20)),
        })
    return attack_config


def apply_visual_noise_to_video(
    video_path: str,
    config: dict,
    progress_callback: Optional[Callable] = None,
) -> str:
    """Stream visual noise over a completed video while preserving its audio."""
    if not config.get("visual_noise_enabled", False):
        return video_path

    source = str(video_path)
    temp_output = source + ".visual_noise.mp4"
    info = get_video_info(source)
    try:
        reconstruct_streaming(
            video_path=source,
            output_path=temp_output,
            fps=info["fps"],
            apply_fn=lambda frame: visual_noise_from_config(frame, config),
            original_video_path=source,
            progress_callback=progress_callback,
            progress_base=90,
            progress_range=8,
        )
        shutil.move(temp_output, source)
        return source
    finally:
        from pathlib import Path
        Path(temp_output).unlink(missing_ok=True)


@artifact_only_video_pipeline
def run_pipeline(
    job: Job,
    video_path: str,
    progress_callback: Optional[Callable] = None,
    manage_job_lifecycle: bool = True,
) -> Dict[str, Any]:
    """Execute the full adversarial perturbation pipeline.

    Stages:
    1. Frame extraction (0-10%)
    2. Original classification (10-30%)
    3. Adversarial perturbation (30-80%)
    4. Verification classification (80-90%)
    5. Video reconstruction (90-100%)

    Args:
        job: Job object with config.
        video_path: Path to the input video.
        progress_callback: fn(percent, message) for progress updates.

    Returns:
        Results dict with original/perturbed classifications and output path.
    """
    config = job.config
    is_hv7 = config.get("hide_mode") == "hide_video_7"
    is_hv2 = config.get("hide_mode") == "hide_video_2"
    face_validation_requested = bool(
        config.get("face_attack") or config.get("face_validation")
    )
    variations_enabled = (
        config.get("hide_mode") in {"hide_video_2", "hide_video_7"}
        and config.get("hv2_variation_mode", "none") != "none"
    )

    def publish_progress(pct, msg):
        if progress_callback:
            progress_callback(pct, msg)
        if manage_job_lifecycle:
            job_manager.update_progress(
                job.job_id,
                percent=pct,
                stage=msg,
            )

    def progress(pct, msg):
        scale = (
            0.6
            if variations_enabled
            else 0.9
            if is_hv7
            else 0.98
            if is_hv2 and face_validation_requested
            else 1.0
        )
        publish_progress(pct * scale, msg)

    try:
        hide_mode = config.get("hide_mode", "hide_video_1")
        is_hv3 = hide_mode == "hide_video_3"

        if hide_mode == "media_tools":
            return _run_media_tools_pipeline(
                job, video_path, progress, manage_job_lifecycle
            )

        # HV4: adversarial ASR audio attack — audio-only, bypasses frame pipeline.
        if hide_mode == "hide_video_4":
            return _run_hv4_pipeline(
                job, video_path, config, progress, manage_job_lifecycle
            )

        # HV5 owns a defensive, streaming composition and must bypass the
        # legacy pipeline that retains every decoded frame in memory.
        if hide_mode == "hide_video_5":
            return _run_hv5_pipeline(
                job, video_path, progress, manage_job_lifecycle
            )

        if hide_mode == "hide_video_6":
            return _run_hv6_pipeline(
                job, video_path, progress, manage_job_lifecycle
            )

        # Image modules: a single still image is a "1-frame video". Route it to
        # the dedicated (much simpler) image pipeline that reuses the same
        # adversarial engine on one frame and writes a PNG.
        if hide_mode in ("hide_image_1", "hide_image_2"):
            return _run_image_pipeline(
                job, video_path, config, progress, manage_job_lifecycle
            )

        # Resolve quality preset
        quality = config.get("quality", "standard")
        preset = QUALITY_PRESETS.get(quality, QUALITY_PRESETS["standard"])
        method = config.get("method", preset["method"])
        keyframe_interval = config.get("keyframe_interval", preset["keyframe_interval"])
        steps = config.get("steps", preset["pgd_steps"])

        # Build attack config
        attack_config = {
            "hide_mode": hide_mode,
            "target_model": config.get("target_model", "both"),
            "method": method,
            "eps": config.get("eps", 4 / 255),
            "alpha": config.get("alpha", 1 / 255),
            "steps": steps,
            "yolo_mode": config.get("yolo_mode", "suppress"),
            "yolo_target_class": config.get("yolo_target_class"),
            "clip_target_text": config.get("clip_target_text", "an empty room"),
            "clip_original_text": config.get("clip_original_text"),
            "lambda_yolo": config.get("lambda_yolo", 0.5),
            "lambda_clip": config.get("lambda_clip", 0.5),
            # LSB settings
            "lsb_mode": config.get("lsb_mode", "cloak"),
            "lsb_intensity": config.get("lsb_intensity", 0.8),
            "lsb_affect_bits": config.get("lsb_affect_bits", 1),
            "visual_noise_enabled": config.get("visual_noise_enabled", False),
            "visual_noise_type": config.get("visual_noise_type", "gaussian"),
            "visual_noise_intensity": config.get("visual_noise_intensity", 0.5),
        }

        # Robustness features
        attack_config["compression_robust"] = config.get("compression_robust", False)
        attack_config["hash_attack"] = config.get("hash_attack", False)
        attack_config["lambda_hash"] = config.get("lambda_hash", 0.3)
        attack_config["embedding_diversity"] = config.get("embedding_diversity", False)
        attack_config["lambda_diversity"] = config.get("lambda_diversity", 0.3)

        # NSFW suppression attack
        attack_config["nsfw_attack"] = config.get("nsfw_attack", False)
        attack_config["lambda_nsfw"] = config.get("lambda_nsfw", 0.4)
        attack_config["nsfw_feature_weight"] = config.get("nsfw_feature_weight", 0.5)

        # OCR text suppression attack
        attack_config["ocr_attack"] = config.get("ocr_attack", False)
        attack_config["lambda_ocr"] = config.get("lambda_ocr", 0.3)
        attack_config["ocr_feature_weight"] = config.get("ocr_feature_weight", 0.5)

        # Face identity disruption attack
        attack_config["face_attack"] = config.get("face_attack", False)
        attack_config["lambda_face"] = config.get("lambda_face", 0.3)
        attack_config["face_feature_weight"] = config.get("face_feature_weight", 0.5)
        attack_config["face_mode"] = config.get("face_mode", "disrupt")
        attack_config["face_reference_id"] = config.get("face_reference_id")
        attack_config["face_ensemble"] = config.get("face_ensemble", False)
        attack_config["face_freq_attack"] = config.get("face_freq_attack", False)
        attack_config["face_makeup_attack"] = config.get("face_makeup_attack", False)

        # Ensemble attack config
        if config.get("ensemble_enabled"):
            attack_config["ensemble_models"] = config.get(
                "ensemble_models", ["yolov8n", "ViT-B/32", "resnet50"]
            )

        # HV3: Force OCR-only adversarial config
        if is_hv3:
            attack_config["hide_mode"] = "hide_video_1"  # Use adversarial engine
            attack_config["target_model"] = "both"  # CombinedAttack required for OCR
            attack_config["_original_hide_mode"] = "hide_video_3"
            attack_config["lambda_yolo"] = 0.0
            attack_config["lambda_clip"] = 0.0
            attack_config["ocr_attack"] = True
            attack_config["lambda_ocr"] = config.get("lambda_ocr", 1.0)
            attack_config["ocr_feature_weight"] = config.get("ocr_feature_weight", 0.5)
            attack_config["face_attack"] = False
            attack_config["nsfw_attack"] = False
            attack_config["hash_attack"] = False
            attack_config["embedding_diversity"] = False
            attack_config["compression_robust"] = False
            logger.info(
                f"HV3 mode: OCR-only adversarial, lambda_ocr={attack_config['lambda_ocr']}"
            )

        # Audio perturbation config
        audio_perturb_config = None
        if config.get("audio_perturb"):
            audio_perturb_config = {
                "enabled": True,
                "intensity": config.get("audio_intensity", 0.5),
                "mode": config.get("audio_mode", "combined"),
                "seed": config.get("seed"),
            }

        # HV3: force audio perturbation on (core feature of this mode)
        if is_hv3 and audio_perturb_config is None:
            audio_perturb_config = {
                "enabled": True,
                "intensity": config.get("audio_intensity", 0.5),
                "mode": config.get("audio_mode", "combined"),
            }

        text_prompts = config.get("text_prompts", DEFAULT_CLIP_PROMPTS)
        # Ensure target text is in prompts
        target_text = attack_config["clip_target_text"]
        if target_text not in text_prompts:
            text_prompts = [target_text] + text_prompts

        batch_size = config.get("batch_size", 8)

        # Plain HV2 is a frame-local numpy transform. Keeping every decoded
        # Full-HD frame in a Python list can exhaust Docker's memory before
        # perturbation starts, so sample only what classification needs and
        # stream the actual transform directly into the output video.
        if (
            hide_mode in {"hide_video_2", "hide_video_7"}
            and (hide_mode == "hide_video_7" or config.get("hv2_robustness", "classic") != "classic" or (
                not attack_config.get("ocr_attack") and not attack_config.get("face_attack")
            ))
        ):
            hv2_attack_config = {**attack_config, "hide_mode": "hide_video_2"}
            prepared_audio = None
            pipeline_config = config
            try:
                if hide_mode == "hide_video_7":
                    job_dir = Path(getattr(job, "job_dir", Path(video_path).parent))
                    prepared_audio = normalize_hv7_visual_audio(
                        Path(video_path), job_dir / ".hv7-prepared-audio.m4a",
                        audio_only=True,
                    )
                if prepared_audio:
                    pipeline_config = {
                        **config, "_prepared_audio_path": str(prepared_audio),
                    }
                base_results = _run_hv2_streaming_pipeline(
                    job=job,
                    video_path=video_path,
                    config=pipeline_config,
                    attack_config=hv2_attack_config,
                    text_prompts=text_prompts,
                    batch_size=batch_size,
                    progress=progress,
                    audio_perturb_config=audio_perturb_config,
                    manage_job_lifecycle=False,
                )
            finally:
                if prepared_audio:
                    prepared_audio.unlink(missing_ok=True)
            if hide_mode == "hide_video_7":
                return complete_hv7_job(
                    job, base_results, publish_progress, manage_job_lifecycle,
                    video_path,
                )
            return _complete_hv2_job(
                job, base_results, publish_progress, manage_job_lifecycle,
                video_path,
            )

        # Check for UAP mode
        uap_mode = config.get("uap_mode", False) or preset.get("uap_mode", False)
        if uap_mode and (hide_mode == "hide_video_1" or is_hv3):
            attack_config["uap_mode"] = True
            attack_config["uap_epochs"] = config.get(
                "uap_epochs", preset.get("uap_epochs", 5)
            )
            attack_config["uap_sample_size"] = config.get(
                "uap_sample_size", preset.get("uap_sample_size", 15)
            )
            metadata_config = {
                "metadata_clean": config.get("metadata_clean", True),
                "metadata_mode": config.get("metadata_mode", "strip"),
                "metadata_seed": config.get("metadata_seed"),
                "metadata_include_location": config.get("metadata_include_location", False),
            }
            return _run_uap_pipeline(
                job, video_path, attack_config, text_prompts,
                batch_size, progress, audio_perturb_config,
                metadata_config=metadata_config,
                manage_job_lifecycle=manage_job_lifecycle,
            )

        # For Hide Video 2 (LSB), process every frame (fast, no GPU)
        if hide_mode == "hide_video_2":
            keyframe_interval = 1

        # ── Stage 1: Frame extraction ──
        progress(0, "Extracting frames...")
        video_info = get_video_info(video_path)
        logger.info(f"Video info: {video_info}")

        # Auto-downscale very large videos to Full HD before loading frames into
        # memory. A 1440x2560 clip decoded at full size needs tens of GB of RAM
        # (and freezes the machine); fitting the longest side to 1920 keeps good
        # quality while making it processable. Normal <=1080p videos are untouched.
        src_w = video_info["width"]
        src_h = video_info["height"]
        long_side = max(src_w, src_h)
        resize_dims = None
        if long_side > PROCESSING_MAX_LONG_SIDE:
            scale = PROCESSING_MAX_LONG_SIDE / long_side
            # Keep dimensions even (H.264 requires it).
            new_w = int(round(src_w * scale)) & ~1
            new_h = int(round(src_h * scale)) & ~1
            resize_dims = (new_w, new_h)
            logger.info(
                f"Downscaling {src_w}x{src_h} -> {new_w}x{new_h} "
                f"(long side {long_side} > {PROCESSING_MAX_LONG_SIDE})"
            )

        frames = []
        frame_indices = []
        total_frames = video_info["total_frames"]

        for idx, frame in extract_frames(video_path):
            if resize_dims is not None:
                frame = cv2.resize(frame, resize_dims, interpolation=cv2.INTER_AREA)
            frames.append(frame)
            frame_indices.append(idx)

            if len(frames) % 100 == 0:
                progress(
                    10 * (len(frames) / total_frames),
                    f"Extracting frame {len(frames)}/{total_frames}",
                )

        progress(10, f"Extracted {len(frames)} frames")
        logger.info(f"Extracted {len(frames)} frames")

        # Record the actual processed resolution so the results reflect reality.
        if resize_dims is not None:
            video_info = {**video_info, "width": resize_dims[0], "height": resize_dims[1]}

        # ── Sample frames for classification (much faster than classifying all) ──
        max_classify_frames = config.get("max_classify_frames", 30)
        if len(frames) > max_classify_frames:
            step = len(frames) // max_classify_frames
            classify_indices = list(range(0, len(frames), step))[:max_classify_frames]
        else:
            classify_indices = list(range(len(frames)))
        classify_sample = [frames[i] for i in classify_indices]
        logger.info(f"Classifying {len(classify_sample)} sampled frames (out of {len(frames)})")

        # ── Stage 2: Original classification (sampled) ──
        progress(10, f"Classifying {len(classify_sample)} sampled frames...")
        original_results = classify_frames(
            classify_sample,
            text_prompts=text_prompts,
            batch_size=batch_size * 2,
            progress_callback=lambda p, m: progress(p, m),
            progress_base=10,
            progress_range=15,
        )
        original_summary = format_classification_summary(original_results)
        progress(25, "Original classification complete")

        # ── Stage 3: Perturbation ──
        hv2_needs_adversarial = (
            hide_mode == "hide_video_2"
            and (attack_config.get("ocr_attack") or attack_config.get("face_attack"))
        )

        if hv2_needs_adversarial:
            # Two-pass pipeline: adversarial (OCR/Face only) → LSB
            # Determine if face or OCR is the primary attack for aggressive tuning
            _face_only = attack_config.get("face_attack") and not attack_config.get("ocr_attack")
            _ocr_only = attack_config.get("ocr_attack") and not attack_config.get("face_attack")
            _has_face = bool(attack_config.get("face_attack"))

            # Aggressive params: when face/ocr is sole attack, maximize its lambda
            # Face: higher eps (12/255) compensates fewer steps (8) for speed
            # NOTE: eps from frontend is always 4/255 (Pydantic default), so we override it
            _two_pass_eps = 12 / 255 if _has_face else 4 / 255
            _two_pass_steps = 8 if _face_only else (8 if _ocr_only else 5)
            _two_pass_lambda_face = 1.0 if _face_only else attack_config.get("lambda_face", 0.5)
            _two_pass_lambda_ocr = 1.0 if _ocr_only else attack_config.get("lambda_ocr", 0.5)
            # Face-only: wider keyframe interval (10) since face region is spatially
            # consistent and interpolation carries perturbation well
            _two_pass_kf_interval = 10 if _face_only else keyframe_interval

            progress(25, "Pass 1/2: Adversarial perturbation (Anti-OCR/Face)...")
            logger.info(
                f"HV2 two-pass params: eps={_two_pass_eps:.4f}, "
                f"steps={_two_pass_steps}, kf_interval={_two_pass_kf_interval}, "
                f"lambda_face={_two_pass_lambda_face}, lambda_ocr={_two_pass_lambda_ocr}"
            )
            adv_config = {
                "hide_mode": "hide_video_1",
                "target_model": "both",
                "method": attack_config.get("method", "pgd"),
                "eps": _two_pass_eps,
                "alpha": attack_config.get("alpha", 1 / 255),
                "steps": _two_pass_steps,
                "lambda_yolo": 0.0,
                "lambda_clip": 0.0,
                "yolo_mode": "suppress",
                "clip_target_text": "an empty room",
                "ocr_attack": attack_config.get("ocr_attack", False),
                "lambda_ocr": _two_pass_lambda_ocr,
                "ocr_feature_weight": attack_config.get("ocr_feature_weight", 0.5),
                "face_attack": attack_config.get("face_attack", False),
                "lambda_face": _two_pass_lambda_face,
                "face_feature_weight": attack_config.get("face_feature_weight", 0.5),
                "face_mode": attack_config.get("face_mode", "disrupt"),
                "face_reference_id": attack_config.get("face_reference_id"),
                "face_ensemble": attack_config.get("face_ensemble", False),
                "face_freq_attack": attack_config.get("face_freq_attack", False),
                "face_makeup_attack": attack_config.get("face_makeup_attack", False),
                "compression_robust": False,
                "hash_attack": False,
                "embedding_diversity": False,
                "nsfw_attack": False,
            }
            adv_attack = create_attack(adv_config)
            frames = perturb_frames_batch(
                frames,
                attack=adv_attack,
                batch_size=batch_size,
                keyframe_interval=_two_pass_kf_interval,
                progress_callback=lambda p, m: progress(p, m),
                progress_base=25,
                progress_range=27,
            )
            progress(52, "Pass 1 complete. Pass 2/2: LSB steganography...")
            logger.info("HV2 two-pass: adversarial perturbation applied, now applying LSB")

            attack = create_attack(attack_config)
            perturbed_frames = perturb_frames_batch(
                frames,
                attack=attack,
                batch_size=64,
                keyframe_interval=1,
                progress_callback=lambda p, m: progress(p, m),
                progress_base=52,
                progress_range=28,
            )
        elif hide_mode == "hide_video_2":
            progress(25, "Applying LSB steganography (Hide Video 2)...")
            attack = create_attack(attack_config)
            perturbed_frames = perturb_frames_batch(
                frames,
                attack=attack,
                batch_size=64,
                keyframe_interval=keyframe_interval,
                progress_callback=lambda p, m: progress(p, m),
                progress_base=25,
                progress_range=55,
            )
        else:
            _mode_label = "Hide Video 3 — OCR + Audio" if is_hv3 else "Hide Video 1"
            progress(25, f"Generating adversarial perturbations ({_mode_label})...")
            attack = create_attack(attack_config)
            perturbed_frames = perturb_frames_batch(
                frames,
                attack=attack,
                batch_size=batch_size,
                keyframe_interval=keyframe_interval,
                progress_callback=lambda p, m: progress(p, m),
                progress_base=25,
                progress_range=55,
            )
        if config.get("visual_noise_enabled", False):
            progress(79, "Applying visual pixel noise...")
            perturbed_frames = [
                visual_noise_from_config(frame, config) for frame in perturbed_frames
            ]
        progress(80, "Perturbations generated")

        # ── Stage 4: Verification classification (sampled, skip for fast modes) ──
        skip_verify = quality in ("preview", "fast") or hide_mode == "hide_video_2" or is_hv3
        robustness_metrics = {}
        if skip_verify:
            progress(90, "Skipping verification (fast mode)")
            perturbed_summary = {"note": "Verification skipped for speed"}
            perturbed_results = {"yolo": [], "clip": []}
        else:
            progress(80, f"Verifying {len(classify_sample)} sampled frames...")
            perturbed_sample = [perturbed_frames[i] for i in classify_indices]
            perturbed_results = classify_frames(
                perturbed_sample,
                text_prompts=text_prompts,
                batch_size=batch_size * 2,
                progress_callback=lambda p, m: progress(p, m),
                progress_base=80,
                progress_range=8,
            )
            perturbed_summary = format_classification_summary(perturbed_results)

            # Compute robustness metrics (hash + embedding)
            robustness_metrics = _compute_robustness_metrics(
                classify_sample, perturbed_sample, attack_config,
            )

            progress(90, "Verification complete")

        # ── Stage 5: Video reconstruction ──
        progress(90, "Reconstructing video...")
        output_path = str(job.output_video_path)
        reconstruct_from_frames(
            perturbed_frames,
            output_path=output_path,
            fps=video_info["fps"],
            original_video_path=video_path,
            progress_callback=lambda p, m: progress(p, m),
            progress_base=90,
            progress_range=8,
            audio_perturb_config=audio_perturb_config,
            prepared_audio_path=config.get("_prepared_audio_path"),
        )

        # ── Stage 6: Metadata processing ──
        metadata_result = {"enabled": False}
        if config.get("metadata_clean", True):
            metadata_mode = config.get("metadata_mode", "strip")
            progress(98, f"Processing metadata ({metadata_mode})...")
            import tempfile
            temp_meta = output_path + ".meta_tmp.mp4"
            evidence = process_metadata(
                output_path, temp_meta, mode=metadata_mode,
                seed=config.get("metadata_seed"),
                include_location=bool(config.get("metadata_include_location", False)),
            )
            if metadata_processing_succeeded(evidence):
                import shutil
                shutil.move(temp_meta, output_path)
                logger.info(f"Metadata {metadata_mode} applied to {output_path}")
                metadata_result = {
                    "enabled": True,
                    **metadata_processing_report(evidence, metadata_mode),
                }
            else:
                # Clean up temp file if it exists
                import os
                if os.path.exists(temp_meta):
                    os.remove(temp_meta)
                logger.warning("Metadata processing failed, keeping original")
                metadata_result = {
                    "enabled": True,
                    **metadata_processing_report(evidence, metadata_mode),
                }

        progress(100, "Complete!")

        # Build results
        results = {
            "video_info": video_info,
            "hide_mode": hide_mode,
            "original": {
                "summary": original_summary,
                "per_frame": _sample_results(original_results, max_frames=100),
            },
            "perturbed": {
                "summary": perturbed_summary,
                "per_frame": _sample_results(perturbed_results, max_frames=100),
            },
            "attack_config": attack_config,
            "metadata": metadata_result,
            "output_video": output_path,
        }
        if robustness_metrics:
            results["robustness_metrics"] = robustness_metrics

        if hide_mode == "hide_video_2":
            # The legacy materialized-frame reconstructor still reencodes with
            # libx264. Never infer NVENC from the worker's capability alone.
            results.update(encoder_metadata("libx264", gpu_enabled=gpu_acceleration_enabled()))
            return _complete_hv2_job(
                job, results, publish_progress, manage_job_lifecycle,
                video_path,
            )
        if manage_job_lifecycle:
            job_manager.mark_completed(job.job_id, results)
        return results

    except Exception as e:
        error_msg = f"{type(e).__name__}: {str(e)}\n{traceback.format_exc()}"
        logger.error(f"Pipeline failed: {error_msg}")
        if manage_job_lifecycle:
            job_manager.mark_failed(job.job_id, error_msg)
        raise


def _complete_hv2_job(
    job, base_results, progress, manage_job_lifecycle, source_path=None,
):
    validation_requested = bool(
        job.config.get("face_attack") or job.config.get("face_validation")
    )

    def finalization_progress(pct, msg):
        progress(min(pct, 98) if validation_requested else pct, msg)

    results = run_hv2_variations(job, base_results, finalization_progress)
    if validation_requested:
        progress(99, "Validando o resultado com o modelo facial independente...")
    results = attach_optional_model_validation(
        results,
        config=job.config,
        source_path=source_path,
    )
    results = attach_delivery_status(results)
    if manage_job_lifecycle:
        records = results.pop("_artifact_records", [])
        job_manager.register_artifacts(job.job_id, records)
        job_manager.mark_completed(job.job_id, results)
    elif "_artifact_records" in results:
        results["artifacts"] = results.pop("_artifact_records")
    progress(100, "HV2 concluído")
    return results


def _run_hv2_streaming_pipeline(
    job: "Job",
    video_path: str,
    config: dict,
    attack_config: dict,
    text_prompts: list,
    batch_size: int,
    progress,
    audio_perturb_config: dict = None,
    manage_job_lifecycle: bool = True,
) -> dict:
    """Run plain LSB HV2 without retaining the decoded video in memory."""
    pipeline_started_at = time.perf_counter()
    processing_times_ms = {}
    video_info = get_video_info(video_path)
    original_results = {"yolo": [], "clip": []}
    original_summary = {
        "status": "not_applicable",
        "note": "Plain HV2 does not load YOLO or CLIP",
    }
    progress(0, "Preparing streaming HV2...")

    signature = None
    composed_attack = None
    lsb_attack = None
    executed_frame_modules = []

    def record(*modules):
        for module in modules:
            if module not in executed_frame_modules:
                executed_frame_modules.append(module)

    def apply_selected_processors(frame):
        if composed_attack is None:
            return frame
        result = composed_attack.perturb_frames([frame])[0]
        record(*(
            module for option, module in (("ocr_attack", "anti_ocr"), ("face_attack", "anti_face"))
            if attack_config.get(option)
        ))
        return result

    profile_name = config.get("hv2_robustness", "classic")
    if attack_config.get("face_attack") or attack_config.get("ocr_attack"):
        composed_config = dict(attack_config)
        composed_config.update(hide_mode="hide_video_1", target_model="both")
        if profile_name == "classic":
            composed_config.update(lambda_yolo=0.0, lambda_clip=0.0)
        composed_attack = create_attack(composed_config)
    if profile_name != "classic":
        from backend.core.hv2_signature import SignatureTransform
        signature = SignatureTransform(profile_name)
        lsb_config = dict(attack_config)
        lsb_config.update(hide_mode="hide_video_2", face_attack=False, ocr_attack=False)
        lsb_attack = create_attack(lsb_config)
        def apply_hv2(frame):
            transformed = apply_selected_processors(frame)
            transformed = lsb_attack.perturb_frames([transformed])[0]
            record("lsb")
            if config.get("visual_noise_enabled", False):
                transformed = visual_noise_from_config(transformed, config)
                record("visual_noise")
            # Write the robust signature last so the requested transforms do
            # not erase the DCT/QIM/ECC payload before delivery validation.
            result = signature(transformed)
            record("robust_signature")
            return result
    else:
        attack = create_attack(attack_config)

        def apply_hv2(frame):
            perturbed = attack.perturb_frames([apply_selected_processors(frame)])[0]
            record("lsb")
            if config.get("visual_noise_enabled", False):
                perturbed = visual_noise_from_config(perturbed, config)
                record("visual_noise")
            return perturbed

    progress(25, "Applying LSB steganography (streaming)...")
    output_path = str(job.output_video_path)
    stage_started_at = time.perf_counter()
    video_encoder_metadata = {}
    audio_evidence = {
        "status": "pending" if audio_perturb_config and audio_perturb_config.get("enabled")
        else "not_requested",
    }
    _, intended_samples, sample_indices = reconstruct_hv2_streaming(
        video_path=video_path,
        output_path=output_path,
        fps=video_info["fps"],
        apply_fn=apply_hv2,
        original_video_path=video_path,
        progress_callback=lambda p, m: progress(p, m),
        progress_base=25,
        progress_range=70,
        audio_perturb_config=audio_perturb_config,
        video_profile="h264_signature_v1" if signature else "h264",
        prepared_audio_path=config.get("_prepared_audio_path"),
        encoder_metadata_out=video_encoder_metadata,
        audio_metadata_out=audio_evidence,
    )
    processing_times_ms["frame_modules_and_encode"] = round(
        (time.perf_counter() - stage_started_at) * 1000, 3
    )

    metadata_result = {"enabled": False}
    stage_started_at = time.perf_counter()
    if config.get("metadata_clean", True):
        metadata_mode = config.get("metadata_mode", "strip")
        progress(96, f"Processing metadata ({metadata_mode})...")
        temp_meta = output_path + ".meta_tmp.mp4"
        evidence = process_metadata(
            output_path, temp_meta, mode=metadata_mode,
            seed=config.get("metadata_seed"),
            include_location=bool(config.get("metadata_include_location", False)),
        )
        if metadata_processing_succeeded(evidence):
            shutil.move(temp_meta, output_path)
        else:
            from pathlib import Path
            Path(temp_meta).unlink(missing_ok=True)
        metadata_result = {
            "enabled": True,
            **metadata_processing_report(evidence, metadata_mode),
        }
    processing_times_ms["metadata"] = round(
        (time.perf_counter() - stage_started_at) * 1000, 3
    )

    progress(98, "Validating delivered HV2 file...")
    stage_started_at = time.perf_counter()
    delivery_validation = validate_hv2_delivery(
        original_path=video_path,
        output_path=output_path,
        sample_indices=sample_indices,
        intended_samples=intended_samples,
        affect_bits=attack_config.get("lsb_affect_bits", 1),
    )
    processing_times_ms["delivery_validation"] = round(
        (time.perf_counter() - stage_started_at) * 1000, 3
    )

    signature_report = None
    stage_started_at = time.perf_counter()
    if signature:
        from backend.pipeline.hv2_delivery import select_hv2_sample_indices
        signature_report = signature.evaluate_video(
            output_path, select_hv2_sample_indices(video_info["total_frames"], 48),
        )
    processing_times_ms["signature_validation"] = round(
        (time.perf_counter() - stage_started_at) * 1000, 3
    )

    progress(100, "Complete!")
    applied_modules = [
        f"hv2_signature:{profile_name}",
    ]
    if composed_attack is not None:
        applied_modules.append("face_attack" if attack_config.get("face_attack") else "ocr_attack")
        if attack_config.get("face_attack") and attack_config.get("ocr_attack"):
            applied_modules[-1] = "face_attack+ocr_attack"
    if config.get("visual_noise_enabled", False):
        applied_modules.append("visual_noise")
    if audio_evidence.get("status") == "applied":
        applied_modules.append("audio_perturbation")
    if metadata_processing_succeeded(metadata_result):
        applied_modules.append("metadata")

    requested_modules = ["lsb"]
    executed_modules = list(executed_frame_modules)
    if attack_config.get("ocr_attack"):
        requested_modules.insert(0, "anti_ocr")
    if attack_config.get("face_attack"):
        insertion = 1 if attack_config.get("ocr_attack") else 0
        requested_modules.insert(insertion, "anti_face")
    if config.get("visual_noise_enabled", False):
        requested_modules.append("visual_noise")
    if signature is not None:
        requested_modules.append("robust_signature")
    if audio_perturb_config and audio_perturb_config.get("enabled"):
        requested_modules.append("audio_perturbation")
        if audio_evidence.get("status") == "applied":
            executed_modules.append("audio_perturbation")
    if config.get("metadata_clean", True):
        requested_modules.append("metadata")
        if metadata_processing_succeeded(metadata_result):
            executed_modules.append("metadata")
    processing_times_ms["total"] = round(
        (time.perf_counter() - pipeline_started_at) * 1000, 3
    )

    results = {
        "video_info": video_info,
        "hide_mode": "hide_video_2",
        "streaming": True,
        **video_encoder_metadata,
        "video_encode_passes": 1,
        "original": {
            "summary": original_summary,
            "per_frame": _sample_results(original_results, max_frames=100),
        },
        "perturbed": {
            "summary": {
                "note": "Measured on the decoded final MP4",
                "delivery_effect_status": delivery_validation.get("effect_status"),
            },
            "per_frame": {"yolo": [], "clip": []},
        },
        "attack_config": attack_config,
        "metadata": metadata_result,
        "audio_perturbation": audio_evidence,
        "delivery_validation": delivery_validation,
        "hv2_robustness": signature_report,
        "applied_modules": applied_modules,
        "module_execution": {
            "requested": requested_modules,
            "executed": executed_modules,
        },
        "processing_times_ms": processing_times_ms,
        "output_video": output_path,
    }
    if manage_job_lifecycle:
        job_manager.mark_completed(job.job_id, results)
    return results


def _run_image_pipeline(
    job: "Job",
    image_path: str,
    config: dict,
    progress,
    manage_job_lifecycle: bool = True,
) -> dict:
    """Run the adversarial pipeline on a single still image.

    A still image is treated as a one-frame video: the same attack engine used
    for video (``create_attack`` + ``attack.perturb_frames``) is applied to the
    single frame, and the result is written as a lossless PNG.

    - ``hide_image_1``: adversarial perturbation vs. YOLO + CLIP (like HV1).
    - ``hide_image_2``: all combined attacks (Face + OCR + NSFW + Hash).
    """
    import cv2

    hide_mode = config.get("hide_mode", "hide_image_1")

    # ── Stage 1: Load image ──
    progress(0, "Carregando imagem...")
    img = cv2.imread(image_path)
    if img is None:
        raise ValueError(f"Nao foi possivel ler a imagem: {image_path}")

    # ── Build attack config (reuse the video config keys) ──
    quality = config.get("quality", "standard")
    attack_config = build_image_attack_config(config)

    text_prompts = config.get("text_prompts", DEFAULT_CLIP_PROMPTS)
    target_text = attack_config["clip_target_text"]
    if target_text not in text_prompts:
        text_prompts = [target_text] + text_prompts

    # ── Stage 2: Original classification ──
    original_summary = {}
    original_results = {"yolo": [], "clip": []}
    skip_verify = quality in ("preview", "fast")
    if not skip_verify:
        progress(15, "Classificando imagem original...")
        original_results = classify_frames(
            [img], text_prompts=text_prompts, batch_size=1,
            progress_base=15, progress_range=10,
        )
        original_summary = format_classification_summary(original_results)

    # ── Stage 3: Perturbation (single frame) ──
    progress(30, "Gerando perturbacao adversarial...")
    attack = create_attack(attack_config)
    perturbed = attack.perturb_frames([img])[0]
    if config.get("visual_noise_enabled", False):
        progress(78, "Aplicando ruido visual...")
        perturbed = visual_noise_from_config(perturbed, config)
    progress(80, "Perturbacao gerada")

    # Even when the fast profile skips model reclassification, confirm that
    # the delivered pixels changed. A no-op must not be reported as verified.
    pixel_delta = np.abs(
        np.asarray(perturbed, dtype=np.int16) - np.asarray(img, dtype=np.int16)
    )
    changed_channels = int(np.count_nonzero(pixel_delta))
    delivery_validation = {
        "effect_survived": changed_channels > 0,
        "effect_status": "retained" if changed_channels > 0 else "not_retained",
        "changed_channel_values": changed_channels,
        "changed_channel_ratio": float(changed_channels / pixel_delta.size),
        "mean_absolute_delta": float(pixel_delta.mean()),
        "max_absolute_delta": int(pixel_delta.max()),
    }

    # ── Stage 4: Verification classification ──
    perturbed_summary = {"note": "Verification skipped for speed"}
    perturbed_results = {"yolo": [], "clip": []}
    robustness_metrics = {}
    if not skip_verify:
        progress(85, "Verificando imagem protegida...")
        perturbed_results = classify_frames(
            [perturbed], text_prompts=text_prompts, batch_size=1,
            progress_base=85, progress_range=8,
        )
        perturbed_summary = format_classification_summary(perturbed_results)
        robustness_metrics = _compute_robustness_metrics(
            [img], [perturbed], attack_config,
        )

    # ── Stage 5: Save PNG (lossless) ──
    progress(95, "Salvando imagem...")
    output_path = str(job.output_image_path)
    if not cv2.imwrite(output_path, perturbed):
        raise OSError(f"Nao foi possivel salvar a imagem: {output_path}")

    # ── Stage 6: Optional metadata processing ──
    metadata_result = {"enabled": False}
    if config.get("metadata_clean", True):
        metadata_mode = config.get("metadata_mode", "strip")
        progress(98, f"Processando metadados ({metadata_mode})...")
        temp_metadata_path = output_path + ".metadata.png"
        try:
            success = process_image_metadata(
                output_path,
                temp_metadata_path,
                mode=metadata_mode,
                seed=config.get("metadata_seed"),
                include_location=bool(config.get("metadata_include_location", False)),
            )
            if success:
                shutil.move(temp_metadata_path, output_path)
            metadata_result = {
                "enabled": True,
                "mode": metadata_mode,
                "success": success,
            }
        finally:
            from pathlib import Path
            Path(temp_metadata_path).unlink(missing_ok=True)

    progress(100, "Concluido!")

    results = {
        "hide_mode": hide_mode,
        "is_image": True,
        "image_info": {"width": int(img.shape[1]), "height": int(img.shape[0])},
        "original": {
            "summary": original_summary,
            "per_frame": _sample_results(original_results, max_frames=1),
        },
        "perturbed": {
            "summary": perturbed_summary,
            "per_frame": _sample_results(perturbed_results, max_frames=1),
        },
        "attack_config": attack_config,
        "metadata": metadata_result,
        "delivery_validation": delivery_validation,
        "output_image": output_path,
    }
    if robustness_metrics:
        results["robustness_metrics"] = robustness_metrics

    results = attach_delivery_status(results)

    if manage_job_lifecycle:
        job_manager.mark_completed(job.job_id, results)
    return results


def _run_hv4_pipeline(
    job: "Job",
    video_path: str,
    config: dict,
    progress,
    manage_job_lifecycle: bool = True,
) -> dict:
    """Run the HV4 pipeline: targeted adversarial ASR attack on the audio.

    The video frames are untouched; only the audio is perturbed so that the
    Whisper ASR transcribes the user's target text ("Text B"), while a human
    still hears the original ("Text A"). Research / robustness-testing tool.
    """
    from backend.audio.asr_attack import attack_video_audio

    target_text = (config.get("hv4_target_text") or "").strip()
    if not target_text:
        raise ValueError("HV4 requires 'hv4_target_text' (the Text B to target).")

    progress(0, "Hide Video 4 — adversarial ASR audio attack...")
    output_path = str(job.output_video_path)

    result = attack_video_audio(
        video_path=video_path,
        output_path=output_path,
        target_text=target_text,
        model_name=config.get("hv4_model", "tiny"),
        epsilon=config.get("hv4_epsilon", 0.01),
        steps=config.get("hv4_steps", 150),
        lr=config.get("hv4_lr", 0.002),
        language=config.get("hv4_language", "pt"),
        progress_callback=progress,
        verify=True,
    )

    if config.get("visual_noise_enabled", False):
        progress(90, "Applying visual pixel noise...")
        apply_visual_noise_to_video(
            output_path,
            config,
            progress_callback=lambda p, m: progress(p, m),
        )

    # Optional metadata processing (consistent with other modes).
    metadata_result = {"enabled": False}
    if config.get("metadata_clean", True):
        metadata_mode = config.get("metadata_mode", "strip")
        import os
        temp_meta = output_path + ".meta_tmp.mp4"
        evidence = process_metadata(
            output_path, temp_meta, mode=metadata_mode,
            seed=config.get("metadata_seed"),
            include_location=bool(config.get("metadata_include_location", False)),
        )
        if metadata_processing_succeeded(evidence):
            import shutil
            shutil.move(temp_meta, output_path)
            metadata_result = {
                "enabled": True,
                **metadata_processing_report(evidence, metadata_mode),
            }
        else:
            if os.path.exists(temp_meta):
                os.remove(temp_meta)
            metadata_result = {
                "enabled": True,
                **metadata_processing_report(evidence, metadata_mode),
            }

    video_info = get_video_info(video_path)
    results = {
        "video_info": video_info,
        "hide_mode": "hide_video_4",
        "hv4": result,
        "metadata": metadata_result,
        "output_video": output_path,
    }
    if manage_job_lifecycle:
        job_manager.mark_completed(job.job_id, results)
    return results


def _run_uap_pipeline(
    job: "Job",
    video_path: str,
    attack_config: dict,
    text_prompts: list,
    batch_size: int,
    progress,
    audio_perturb_config: dict = None,
    metadata_config: dict = None,
    manage_job_lifecycle: bool = True,
) -> dict:
    """Run the UAP (Universal Adversarial Perturbation) pipeline.

    This pipeline is optimized for low memory and CPU usage:
    1. Sample a small number of frames from the video
    2. Classify the sample
    3. Compute a universal perturbation from the sample
    4. Stream-apply the perturbation to all frames + reconstruct video
    5. Verify on collected samples
    """
    from backend.config import DEFAULT_UAP_SAMPLE_SIZE

    video_info = get_video_info(video_path)
    total_frames = video_info["total_frames"]
    uap_sample_size = attack_config.get("uap_sample_size", DEFAULT_UAP_SAMPLE_SIZE)

    logger.info(
        f"UAP pipeline: {total_frames} frames, sampling {uap_sample_size} frames"
    )

    # ── Stage 1: Sample frame extraction (0-10%) ──
    progress(0, "Sampling frames for UAP...")

    # Compute evenly spaced sample indices
    if total_frames > uap_sample_size:
        step = total_frames // uap_sample_size
        sample_indices_set = set(
            range(0, total_frames, step)
        )
        # Trim to exact sample size
        sample_indices_list = sorted(sample_indices_set)[:uap_sample_size]
        sample_indices_set = set(sample_indices_list)
    else:
        sample_indices_set = set(range(total_frames))

    sample_frames = []
    for idx, frame in extract_frames(video_path):
        if idx in sample_indices_set:
            sample_frames.append(frame)
        if len(sample_frames) >= len(sample_indices_set):
            break  # Got all samples, stop early

    progress(10, f"Sampled {len(sample_frames)} frames")
    logger.info(f"Sampled {len(sample_frames)} frames for UAP")

    # ── Stage 2: Original classification (10-25%) ──
    progress(10, f"Classifying {len(sample_frames)} sampled frames...")
    original_results = classify_frames(
        sample_frames,
        text_prompts=text_prompts,
        batch_size=batch_size * 2,
        progress_callback=lambda p, m: progress(p, m),
        progress_base=10,
        progress_range=15,
    )
    original_summary = format_classification_summary(original_results)
    progress(25, "Original classification complete")

    # ── Stage 3: UAP computation (25-70%) ──
    progress(25, "Computing universal adversarial perturbation...")
    attack = create_attack(attack_config)
    attack.compute_universal_perturbation(
        sample_frames,
        progress_callback=lambda p, m: progress(p, m),
        progress_base=25,
        progress_range=45,
    )
    progress(70, "UAP computed")

    # Free sample frames from memory
    del sample_frames

    # ── Stage 4+5: Streaming apply + reconstruct (70-95%) ──
    progress(70, "Streaming perturbation + reconstruction...")
    output_path = str(job.output_video_path)

    # Collect a few frames for verification
    verify_indices = set(sorted(sample_indices_set)[:min(10, len(sample_indices_set))])

    def apply_uap_and_noise(frame):
        perturbed = attack.apply_perturbation(frame)
        return visual_noise_from_config(perturbed, attack_config)

    _, verify_frames = reconstruct_streaming(
        video_path=video_path,
        output_path=output_path,
        fps=video_info["fps"],
        apply_fn=apply_uap_and_noise,
        original_video_path=video_path,
        progress_callback=lambda p, m: progress(p, m),
        progress_base=70,
        progress_range=25,
        sample_indices=verify_indices,
        audio_perturb_config=audio_perturb_config,
    )
    progress(95, "Video reconstructed")

    # ── Stage 6: Verification (95-100%) ──
    robustness_metrics = {}
    if verify_frames:
        progress(95, f"Verifying {len(verify_frames)} perturbed frames...")
        perturbed_results = classify_frames(
            verify_frames,
            text_prompts=text_prompts,
            batch_size=batch_size * 2,
            progress_callback=lambda p, m: progress(p, m),
            progress_base=95,
            progress_range=3,
        )
        perturbed_summary = format_classification_summary(perturbed_results)

        # Compute robustness metrics using original sample frames
        # Re-extract original sample frames for metric comparison
        orig_verify = []
        for idx, frame in extract_frames(video_path):
            if idx in verify_indices:
                orig_verify.append(frame)
            if len(orig_verify) >= len(verify_indices):
                break
        if orig_verify:
            robustness_metrics = _compute_robustness_metrics(
                orig_verify, verify_frames, attack_config,
            )
    else:
        perturbed_results = {"yolo": [], "clip": []}
        perturbed_summary = {"note": "No verification frames collected"}

    # ── Metadata processing ──
    metadata_result = {"enabled": False}
    if metadata_config and metadata_config.get("metadata_clean", True):
        metadata_mode = metadata_config.get("metadata_mode", "strip")
        progress(99, f"Processing metadata ({metadata_mode})...")
        import tempfile, shutil, os
        temp_meta = output_path + ".meta_tmp.mp4"
        evidence = process_metadata(
            output_path, temp_meta, mode=metadata_mode,
            seed=metadata_config.get("metadata_seed"),
            include_location=bool(metadata_config.get("metadata_include_location", False)),
        )
        if metadata_processing_succeeded(evidence):
            shutil.move(temp_meta, output_path)
            logger.info(f"Metadata {metadata_mode} applied to {output_path}")
            metadata_result = {
                "enabled": True,
                **metadata_processing_report(evidence, metadata_mode),
            }
        else:
            if os.path.exists(temp_meta):
                os.remove(temp_meta)
            logger.warning("Metadata processing failed, keeping original")
            metadata_result = {
                "enabled": True,
                **metadata_processing_report(evidence, metadata_mode),
            }

    progress(100, "Complete!")

    results = {
        "video_info": video_info,
        "hide_mode": attack_config.get("_original_hide_mode", "hide_video_1"),
        "uap_mode": True,
        "original": {
            "summary": original_summary,
            "per_frame": _sample_results(original_results, max_frames=100),
        },
        "perturbed": {
            "summary": perturbed_summary,
            "per_frame": _sample_results(perturbed_results, max_frames=100),
        },
        "attack_config": attack_config,
        "metadata": metadata_result,
        "output_video": output_path,
    }
    if robustness_metrics:
        results["robustness_metrics"] = robustness_metrics

    if manage_job_lifecycle:
        job_manager.mark_completed(job.job_id, results)
    return results


def _compute_robustness_metrics(
    original_frames: List[np.ndarray],
    perturbed_frames: List[np.ndarray],
    attack_config: dict,
) -> dict:
    """Compute hash and embedding distance metrics for verification.

    Only computes metrics that are relevant to the enabled features.
    """
    metrics = {}

    try:
        # Always compute hash metrics (cheap, useful for understanding)
        from backend.attacks.hash_attack import compute_hash_metrics
        hash_metrics = compute_hash_metrics(original_frames, perturbed_frames)
        if hash_metrics:
            metrics["hash"] = hash_metrics
    except Exception as e:
        logger.warning(f"Failed to compute hash metrics: {e}")

    try:
        # Compute embedding distance metrics
        import torch
        import torch.nn.functional as F
        from backend.config import CLIP_INPUT_SIZE
        from backend.attacks.frame_utils import frames_to_tensor
        from backend.models.clip_wrapper import clip_forward_with_grad
        from backend.attacks.embedding_diversity import compute_embedding_distance_metrics
        from backend.core.device import get_device

        device = get_device()
        clip_mean = torch.tensor([0.48145466, 0.4578275, 0.40821073]).view(1, 3, 1, 1).to(device)
        clip_std = torch.tensor([0.26862954, 0.26130258, 0.27577711]).view(1, 3, 1, 1).to(device)

        with torch.no_grad():
            # Encode original frames
            orig_tensor = frames_to_tensor(original_frames, device)
            orig_clip = F.interpolate(
                orig_tensor, size=(CLIP_INPUT_SIZE, CLIP_INPUT_SIZE),
                mode="bilinear", align_corners=False,
            )
            orig_clip = (orig_clip - clip_mean) / clip_std
            orig_features = clip_forward_with_grad(orig_clip)

            # Encode perturbed frames
            pert_tensor = frames_to_tensor(perturbed_frames, device)
            pert_clip = F.interpolate(
                pert_tensor, size=(CLIP_INPUT_SIZE, CLIP_INPUT_SIZE),
                mode="bilinear", align_corners=False,
            )
            pert_clip = (pert_clip - clip_mean) / clip_std
            pert_features = clip_forward_with_grad(pert_clip)

            embedding_metrics = compute_embedding_distance_metrics(
                orig_features, pert_features,
            )
            metrics["embedding"] = embedding_metrics
    except Exception as e:
        logger.warning(f"Failed to compute embedding metrics: {e}")

    return metrics


def _sample_results(
    results: Dict[str, List[Dict]],
    max_frames: int = 100,
) -> Dict[str, List[Dict]]:
    """Sample per-frame results to keep response size manageable.

    For videos with many frames, return evenly spaced samples.
    """
    yolo = results["yolo"]
    clip = results["clip"]
    total = len(yolo)

    if total <= max_frames:
        return results

    step = total // max_frames
    indices = list(range(0, total, step))[:max_frames]

    return {
        "yolo": [yolo[i] for i in indices],
        "clip": [clip[i] for i in indices],
        "sampled": True,
        "sample_indices": indices,
    }
