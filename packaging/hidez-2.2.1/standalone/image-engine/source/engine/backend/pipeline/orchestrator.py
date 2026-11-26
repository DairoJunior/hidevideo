from __future__ import annotations
import logging
import shutil
from typing import Any, Callable, Dict, List, Optional
import cv2
import numpy as np
from backend.config import QUALITY_PRESETS, DEFAULT_CLIP_PROMPTS
from backend.core.visual_noise import visual_noise_from_config
from backend.core.image_metadata import process_image_metadata
from backend.core.image_io import read_image, write_image
from backend.pipeline.classifier import classify_frames, format_classification_summary
from backend.pipeline.perturbation_engine import create_attack
from backend.video_variations.pipeline import attach_delivery_status
logger = logging.getLogger(__name__)
_PUBLIC_IMAGE_PROFILES = {
    'fast': {'method':'fgsm','quality':'fast','steps':1,'eps':4/255,'alpha':1/255},
    'strong': {'method':'pgd','quality':'high','steps':20,'eps':8/255,'alpha':1/255},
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
        "clip_target_text": config.get("clip_target_text", "an empty room"),
        "clip_original_text": config.get("clip_original_text"),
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


def _validate_authorized_mask(mask: np.ndarray, shape: tuple) -> np.ndarray:
    if not isinstance(mask, np.ndarray) or mask.shape != shape:
        raise ValueError("A mascara autorizadora nao corresponde ao frame.")
    if mask.dtype == np.bool_:
        normalized = mask.copy()
    elif np.issubdtype(mask.dtype, np.integer) or np.issubdtype(mask.dtype, np.floating):
        if not np.isfinite(mask).all() or not np.all((mask == 0) | (mask == 1)):
            raise ValueError("A mascara autorizadora e invalida.")
        normalized = mask.astype(bool)
    else:
        raise ValueError("A mascara autorizadora e invalida.")
    if not normalized.any():
        raise ValueError("A mascara autorizadora esta vazia.")
    return normalized


def apply_image_attack_in_memory(
    image_bgr: np.ndarray,
    config: dict,
    authorized_mask: np.ndarray,
    progress: Callable = lambda *_: None,
    *,
    attack=None,
    attack_factory: Optional[Callable] = None,
    noise_fn: Optional[Callable] = None,
):
    """Apply the existing image engine to one in-memory authorized region.

    This is the CelebriFilter bridge for Hide Image 1.  It deliberately avoids
    file I/O, metadata handling and verification classifiers.  The same attack
    object can be supplied for successive frames and is returned to the caller.
    """
    if not isinstance(image_bgr, np.ndarray) or image_bgr.dtype != np.uint8 or image_bgr.ndim != 3 or image_bgr.shape[2] != 3:
        raise ValueError("O frame BGR e invalido.")
    if not isinstance(config, dict) or config.get("hide_mode") != "hide_image_1":
        raise ValueError("O motor em memoria aceita somente Hide Image 1.")
    if not callable(progress):
        raise ValueError("O retorno de progresso e invalido.")
    mask = _validate_authorized_mask(authorized_mask, image_bgr.shape[:2])
    original = image_bgr.copy()
    resolved = apply_public_image_profile(config)
    attack_config = build_image_attack_config(resolved)
    if attack is None:
        factory = attack_factory or create_attack
        attack = factory(attack_config)
    if not hasattr(attack, "perturb_frames"):
        raise RuntimeError("O motor Hide Image 1 esta indisponivel.")

    progress(30, "Aplicando CelebriFilter Simple...")
    candidates = attack.perturb_frames([original.copy()], authorized_masks=[mask.copy()])
    if not isinstance(candidates, list) or len(candidates) != 1:
        raise RuntimeError("O motor Hide Image 1 retornou um resultado invalido.")
    candidate = candidates[0]
    if not isinstance(candidate, np.ndarray) or candidate.dtype != np.uint8 or candidate.shape != original.shape:
        raise RuntimeError("O motor Hide Image 1 retornou um frame invalido.")
    if resolved.get("visual_noise_enabled", False):
        progress(78, "Aplicando ruido visual autorizado...")
        apply_noise = noise_fn or visual_noise_from_config
        candidate = apply_noise(candidate, resolved)
        if not isinstance(candidate, np.ndarray) or candidate.dtype != np.uint8 or candidate.shape != original.shape:
            raise RuntimeError("O ruido visual retornou um frame invalido.")

    processed = np.where(mask[..., None], candidate, original).astype(np.uint8)
    changed_inside = int(np.count_nonzero(processed[mask] != original[mask]))
    changed_outside = int(np.count_nonzero(processed[~mask] != original[~mask]))
    if changed_outside:
        raise RuntimeError("O motor alterou pixels fora da selecao autorizada.")
    if not changed_inside:
        raise RuntimeError("O processamento nao confirmou alteracao na selecao autorizada.")
    progress(80, "CelebriFilter Simple aplicado.")
    return processed, {
        "engine": "hide_image_1",
        "executedBranches": ["yolo", "clip"],
        "changedInsideMask": changed_inside,
        "changedOutsideMask": changed_outside,
        "visualNoise": bool(resolved.get("visual_noise_enabled", False)),
    }, attack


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
    img = read_image(image_path)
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
    if not write_image(output_path, perturbed):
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

