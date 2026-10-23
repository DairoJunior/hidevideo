"""Processing endpoint: start adversarial perturbation job."""

import asyncio
import logging
import math
import re
import secrets
import shutil
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import List, Literal, Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, field_validator, model_validator

from backend.auth.dependencies import get_current_user
from backend.auth.models import User
from backend.core.job_manager import job_manager, JobStatus
from backend.config import USE_DISTRIBUTED_WORKERS
from backend.api.routes_runtime import is_desktop_runtime, resolve_execution_route
from backend.storage.job_repository import JobQueueFull
from backend.storage.file_store import file_store
from backend.core.metadata_profiles import normalize_metadata_mode
from backend.video_variations.catalog import CATALOG_BY_ID
from backend.runpod.dispatcher import RunPodDispatcher, worker_class_for_module
from backend.models.capability_catalog import required_processor_capabilities
from backend.models.errors import ModelCapabilityUnavailable
from backend.models.worker_readiness import preflight_process_capabilities

logger = logging.getLogger(__name__)

router = APIRouter()

_PROCESS_IDEMPOTENCY_RE = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")


def normalize_process_idempotency_key(value: Optional[str]) -> Optional[str]:
    if value is None or value == "":
        return None
    key = str(value)
    if not _PROCESS_IDEMPOTENCY_RE.fullmatch(key):
        raise ValueError("invalid_process_idempotency_key")
    return key

# Dedicated single-worker executor so that adversarial pipelines run ONE AT A
# TIME. Each pipeline (PGD/FGSM, YOLO/CLIP, ASR) is very CPU/RAM intensive;
# running several concurrently exhausts the machine and freezes it. New jobs
# submitted while one is running simply wait in this executor's internal queue.
_pipeline_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pipeline")
_pipeline_shutdown_event = threading.Event()


class PipelineShutdown(Exception):
    """Raised cooperatively when local processing is being stopped."""


def _check_pipeline_shutdown() -> None:
    if _pipeline_shutdown_event.is_set():
        raise PipelineShutdown("local processing stopped during server restart")


def shutdown_pipeline_executor() -> None:
    """Cancel local jobs still queued when the web process shuts down.

    A running pipeline is allowed to unwind without blocking application
    shutdown; its persisted state is marked interrupted by the startup
    maintenance pass on the next process. Pending futures are cancelled so
    they cannot start after a local restart.
    """
    global _pipeline_executor
    _pipeline_shutdown_event.set()
    executor = _pipeline_executor
    _pipeline_executor = None
    if executor is not None:
        executor.shutdown(wait=False, cancel_futures=True)


def _pipeline_executor_for_submit() -> ThreadPoolExecutor:
    global _pipeline_executor
    if _pipeline_executor is None:
        _pipeline_shutdown_event.clear()
        _pipeline_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pipeline")
    return _pipeline_executor

_HV5_ALLOWED_FIELDS = frozenset({
    "video_id",
    "hide_mode",
    "execution_route",
    "lsb_mode",
    "lsb_intensity",
    "lsb_affect_bits",
    "metadata_clean",
    "metadata_mode",
    "hv5_diversity_intensity",
    "hv5_compression_robust",
    "hv5_compression_quality_min",
    "hv5_compression_quality_max",
    "hv5_ensemble_enabled",
    "hv5_ensemble_profile",
    "hv5_visual_noise_enabled",
    "hv5_visual_noise_type",
    "hv5_visual_noise_intensity",
    "hv5_audio_perturb",
    "hv5_audio_mode",
    "hv5_audio_intensity",
})

_HV6_ALLOWED_FIELDS = frozenset({
    "video_id",
    "hide_mode",
    "execution_route",
    "hv6_strategy",
    "hv6_strength",
    "hv6_face_policy",
    "hv6_face_enabled",
    "hv6_ocr_enabled",
    "hv6_content_enabled",
    "hv6_hash_enabled",
    "hv6_visual_enabled",
    "hv6_visual_type",
    "hv6_visual_intensity",
    "hv6_audio_enabled",
    "hv6_audio_profile",
    "hv6_audio_mode",
    "hv6_audio_intensity",
    "hv6_audio_seed",
    "hv6_metadata_enabled",
    "hv6_metadata_mode",
    "hv6_metadata_seed",
    "hv6_metadata_include_location",
})

_HV7_ALLOWED_FIELDS = frozenset({
    "video_id",
    "hide_mode",
    "execution_route",
    "hv7_audio_upload_id",
    "hv7_lfe_gain_mode",
    "hv7_lfe_gain_db",
    "hv2_robustness",
    "hv2_variation_mode",
    "hv2_variation_template_ids",
    "hv2_variation_count",
    "lsb_mode",
    "lsb_intensity",
    "lsb_affect_bits",
    "visual_noise_enabled",
    "visual_noise_type",
    "visual_noise_intensity",
    "audio_perturb",
    "audio_intensity",
    "audio_mode",
    "metadata_clean",
    "metadata_mode",
    "metadata_seed",
    "metadata_include_location",
    "ocr_attack",
    "lambda_ocr",
    "ocr_feature_weight",
    "face_attack",
    "face_validation",
    "lambda_face",
    "face_feature_weight",
    "face_mode",
    "face_reference_id",
    "face_ensemble",
    "face_freq_attack",
    "face_makeup_attack",
})

_MEDIA_TOOLS_ALLOWED_FIELDS = frozenset({
    "video_id",
    "hide_mode",
    "execution_route",
    "visual_noise_enabled",
    "visual_noise_type",
    "visual_noise_intensity",
    "metadata_clean",
    "metadata_mode",
    "metadata_seed",
    "metadata_include_location",
})

_NON_ADMIN_HV2_TECHNICAL_DEFAULTS = {
    # The public workflow owns a strong, measured profile. Hidden laboratory
    # fields cannot be used to weaken it with a handcrafted request.
    "hv2_robustness": "dct_qim_ecc",
    "lsb_mode": "cloak",
    "lsb_intensity": 0.8,
    "lsb_affect_bits": 1,
    "compression_robust": False,
    "hash_attack": False,
    "embedding_diversity": False,
    "nsfw_attack": False,
    "ocr_attack": False,
    "face_attack": False,
    "face_validation": False,
    "face_reference_id": None,
    "face_ensemble": False,
    "face_freq_attack": False,
    "face_makeup_attack": False,
    "uap_mode": False,
    "ensemble_enabled": False,
}


class ProcessRequest(BaseModel):
    video_id: str
    hide_mode: str = Field(
        default="hide_video_1",
        pattern="^(hide_video_[1-7]|hide_image_[12]|media_tools)$",
    )
    execution_route: str = Field(default="auto", pattern="^(auto|local|cloud)$")
    image_profile: Literal["fast", "strong"] = "strong"
    # Hide Video 1 (adversarial perturbation) settings
    target_model: str = Field(default="both", pattern="^(yolo|clip|both)$")
    method: str = Field(default="pgd", pattern="^(fgsm|pgd)$")
    quality: str = Field(default="standard", pattern="^(preview|fast|standard|high|vps_cpu)$")
    eps: float = Field(default=4 / 255, ge=0, le=32 / 255)
    yolo_mode: str = Field(default="suppress", pattern="^(suppress|misclassify)$")
    yolo_target_class: Optional[int] = None
    clip_target_text: str = Field(default="an empty room")
    clip_original_text: Optional[str] = None
    lambda_yolo: float = Field(default=0.5, ge=0, le=1)
    lambda_clip: float = Field(default=0.5, ge=0, le=1)
    batch_size: int = Field(default=8, ge=1, le=64)
    # UAP mode (Universal Adversarial Perturbation)
    uap_mode: bool = Field(default=False)
    uap_sample_size: int = Field(default=15, ge=5, le=50)
    uap_epochs: int = Field(default=5, ge=1, le=20)
    # Ensemble attack (better transferability)
    ensemble_enabled: bool = Field(default=False)
    ensemble_models: List[str] = Field(default=["yolov8n", "ViT-B/32", "resnet50"])
    # Audio perturbation
    audio_perturb: bool = Field(default=False)
    audio_intensity: float = Field(default=0.5, ge=0.1, le=1.0)
    audio_mode: str = Field(default="combined")
    # Optional pixel noise shared by all video modules.
    visual_noise_enabled: bool = Field(default=False)
    visual_noise_type: str = Field(
        default="gaussian", pattern="^(gaussian|uniform|salt_pepper)$"
    )
    visual_noise_intensity: float = Field(default=0.5, ge=0, le=1)
    # Robustness features
    compression_robust: bool = Field(default=False)
    hash_attack: bool = Field(default=False)
    lambda_hash: float = Field(default=0.3, ge=0, le=1)
    embedding_diversity: bool = Field(default=False)
    lambda_diversity: float = Field(default=0.3, ge=0, le=1)
    # NSFW suppression attack
    nsfw_attack: bool = Field(default=False)
    lambda_nsfw: float = Field(default=0.4, ge=0, le=1)
    nsfw_feature_weight: float = Field(default=0.5, ge=0, le=1)
    # OCR text suppression attack
    ocr_attack: bool = Field(default=False)
    lambda_ocr: float = Field(default=0.3, ge=0, le=1)
    ocr_feature_weight: float = Field(default=0.5, ge=0, le=1)
    # Face identity disruption attack
    face_attack: bool = Field(default=False)
    # Independent, non-blocking post-processing measurement (admin only).
    face_validation: bool = Field(default=False)
    lambda_face: float = Field(default=0.3, ge=0, le=1)
    face_feature_weight: float = Field(default=0.5, ge=0, le=1)
    face_mode: str = Field(default="disrupt", pattern="^(disrupt|impersonate)$")
    face_reference_id: Optional[str] = None
    # Face advanced features
    face_ensemble: bool = Field(default=False)
    face_freq_attack: bool = Field(default=False)
    face_makeup_attack: bool = Field(default=False)
    # Hide Video 2 (LSB steganography) settings
    hv2_robustness: str = Field(default="classic", pattern="^(classic|lsb_dct|dct_qim_ecc)$")
    hv2_variation_mode: Literal["none", "manual", "automatic"] = "none"
    hv2_variation_template_ids: List[str] = Field(default_factory=list)
    hv2_variation_count: int = Field(default=0, ge=0, le=5)

    @model_validator(mode="after")
    def validate_hv2_profile_module(self):
        if self.hv2_robustness != "classic" and self.hide_mode not in {"hide_video_2", "hide_video_7"}:
            raise ValueError("Perfil de robustez disponível somente no HV2 e HV7")
        if self.face_validation and self.hide_mode not in {"hide_video_2", "hide_video_7"}:
            raise ValueError(
                "Validação facial independente disponível somente no HV2 e HV7"
            )
        return self

    lsb_mode: str = Field(default="cloak", pattern="^(cloak|embed)$")
    lsb_intensity: float = Field(default=0.8, ge=0, le=1)
    lsb_affect_bits: int = Field(default=1, ge=1, le=3)
    # Metadata processing
    metadata_clean: bool = Field(default=True)
    metadata_mode: str = Field(
        default="strip",
        pattern="^(preserve|strip|spoof|simulate_iphone|simulate_mobile)$",
    )
    metadata_seed: Optional[int] = None
    metadata_include_location: bool = False
    # Hide Video 4 (adversarial ASR attack) settings
    hv4_target_text: str = Field(default="")
    hv4_language: str = Field(default="pt", pattern="^[a-z]{2}$")
    hv4_model: str = Field(default="tiny", pattern="^(tiny|base|small)$")
    hv4_epsilon: float = Field(default=0.01, ge=0.003, le=0.05)
    hv4_steps: int = Field(default=150, ge=20, le=500)
    # Hide Video 5 (defensive composed pipeline) settings. Model membership
    # remains server-owned; the client can select only a closed profile.
    hv5_diversity_intensity: float = Field(default=0.3, ge=0, le=0.6)
    hv5_compression_robust: bool = Field(default=True)
    hv5_compression_quality_min: int = Field(default=65, ge=40, le=95)
    hv5_compression_quality_max: int = Field(default=90, ge=40, le=95)
    hv5_ensemble_enabled: bool = Field(default=True)
    hv5_ensemble_profile: str = Field(
        default="balanced", pattern="^(light|balanced)$"
    )
    # These layers deliberately have an HV5-owned contract.  They do not
    # inherit the legacy/shared audio or visual-noise request fields.
    hv5_visual_noise_enabled: bool = Field(default=False)
    hv5_visual_noise_type: str = Field(
        default="gaussian", pattern="^(gaussian|uniform|salt_pepper)$"
    )
    hv5_visual_noise_intensity: float = Field(default=0.5, ge=0, le=1)
    hv5_audio_perturb: bool = Field(default=False)
    hv5_audio_mode: str = Field(default="combined")
    hv5_audio_intensity: float = Field(default=0.5, ge=0.1, le=1)
    # Hide Video 6 owns a separate closed contract. Presets and internal
    # weights are resolved by the server; clients select outcomes only.
    hv6_strategy: str = Field(
        default="hybrid", pattern="^(face_track|full_frame|hybrid)$"
    )
    hv6_strength: str = Field(
        default="balanced", pattern="^(light|balanced|intense)$"
    )
    hv6_face_policy: str = Field(
        default="continuous", pattern="^(continuous|strict)$"
    )
    hv6_face_enabled: bool = True
    hv6_ocr_enabled: bool = True
    hv6_content_enabled: bool = True
    hv6_hash_enabled: bool = True
    hv6_visual_enabled: bool = False
    hv6_visual_type: str = Field(
        default="gaussian", pattern="^(gaussian|uniform|salt_pepper)$"
    )
    hv6_visual_intensity: float = Field(default=0.25, ge=0, le=1)
    hv6_audio_enabled: bool = False
    hv6_audio_profile: str = Field(
        default="balanced", pattern="^(gentle|balanced|complete|custom)$"
    )
    hv6_audio_mode: str = Field(default="combined")
    hv6_audio_intensity: float = Field(default=0.35, ge=0.1, le=1)
    hv6_audio_seed: Optional[int] = None
    hv6_metadata_enabled: bool = True
    hv6_metadata_mode: str = Field(
        default="strip",
        pattern="^(preserve|strip|spoof|simulate_iphone|simulate_mobile)$",
    )
    hv6_metadata_seed: Optional[int] = None
    hv6_metadata_include_location: bool = False
    # Hide Audio composes HV2 protection with one owned secondary MP3.
    hv7_audio_upload_id: Optional[str] = Field(default=None, min_length=1, max_length=128)
    hv7_lfe_gain_mode: Literal["original", "attenuated"] = "attenuated"
    hv7_lfe_gain_db: Optional[float] = Field(default=None, ge=-48, le=0)

    @field_validator("hv7_audio_upload_id")
    @classmethod
    def canonicalize_hv7_audio_upload_id(cls, value):
        if value is None:
            return None
        return str(UUID(value))

    @field_validator("metadata_mode", "hv6_metadata_mode")
    @classmethod
    def normalize_metadata_profiles(cls, value):
        return normalize_metadata_mode(value)

    @model_validator(mode="before")
    @classmethod
    def reject_client_variation_seed(cls, value):
        if isinstance(value, dict) and "_hv2_variation_seed" in value:
            raise ValueError("_hv2_variation_seed is server-owned")
        return value

    @model_validator(mode="before")
    @classmethod
    def reject_unknown_hv5_fields(cls, value):
        """Keep legacy payload compatibility while making HV5 fail closed."""
        if isinstance(value, dict) and value.get("hide_mode") == "hide_video_5":
            disallowed = set(value).difference(_HV5_ALLOWED_FIELDS)
            if disallowed:
                raise ValueError("fields are not allowed for hide_video_5")
        return value

    @model_validator(mode="before")
    @classmethod
    def reject_unknown_hv6_fields(cls, value):
        if isinstance(value, dict) and value.get("hide_mode") == "hide_video_6":
            disallowed = set(value).difference(_HV6_ALLOWED_FIELDS)
            if disallowed:
                raise ValueError("fields are not allowed for hide_video_6")
        return value

    @model_validator(mode="before")
    @classmethod
    def reject_unknown_hv7_fields(cls, value):
        if isinstance(value, dict) and value.get("hide_mode") == "hide_video_7":
            disallowed = set(value).difference(_HV7_ALLOWED_FIELDS)
            if disallowed:
                raise ValueError("fields are not allowed for hide_video_7")
        return value

    @model_validator(mode="before")
    @classmethod
    def reject_unknown_media_tools_fields(cls, value):
        if isinstance(value, dict) and value.get("hide_mode") == "media_tools":
            disallowed = set(value).difference(_MEDIA_TOOLS_ALLOWED_FIELDS)
            if disallowed:
                raise ValueError("fields are not allowed for media_tools")
        return value

    @model_validator(mode="after")
    def validate_hv2_variations(self):
        mode = self.hv2_variation_mode
        template_ids = self.hv2_variation_template_ids
        count = self.hv2_variation_count

        if mode == "none":
            if template_ids or count != 0:
                raise ValueError("disabled HV2 variations cannot include selections")
        elif mode == "manual":
            if count != 0:
                raise ValueError("manual HV2 variations cannot include a count")
            if not 1 <= len(template_ids) <= 5:
                raise ValueError("manual HV2 variations require one to five profiles")
            if len(set(template_ids)) != len(template_ids):
                raise ValueError("manual HV2 variation profiles must be unique")
            if any(template_id not in CATALOG_BY_ID for template_id in template_ids):
                raise ValueError("unknown HV2 variation profile")
        elif template_ids or not 1 <= count <= 5:
            raise ValueError("automatic HV2 variations require a count from one to five")

        if mode != "none" and self.hide_mode not in {"hide_video_2", "hide_video_7"}:
            raise ValueError("video variations are available only in HV2 and HV7")
        return self

    @model_validator(mode="after")
    def validate_hv7_secondary_upload(self):
        if self.hide_mode == "hide_video_7" and not (self.hv7_audio_upload_id or "").strip():
            raise ValueError("HV7 requires an MP3 upload")
        return self

    @model_validator(mode="after")
    def validate_hv5_compression_range(self):
        if (
            self.hide_mode == "hide_video_5"
            and self.hv5_compression_quality_min > self.hv5_compression_quality_max
        ):
            raise ValueError("hv5 compression quality range is invalid")
        return self

    @model_validator(mode="after")
    def validate_hv6_targets(self):
        if self.hide_mode == "hide_video_6" and not any((
            self.hv6_face_enabled,
            self.hv6_ocr_enabled,
            self.hv6_content_enabled,
            self.hv6_hash_enabled,
        )):
            raise ValueError("hide_video_6 requires at least one protection target")
        return self

    @model_validator(mode="after")
    def validate_media_tools_operations(self):
        if (
            self.hide_mode == "media_tools"
            and not self.metadata_clean
            and not self.visual_noise_enabled
        ):
            raise ValueError("media_tools requires at least one selected operation")
        return self

    @field_validator("hv4_target_text")
    @classmethod
    def validate_hv4_target(cls, v, info):
        # Only enforce non-empty when HV4 is the selected mode.
        mode = info.data.get("hide_mode")
        if mode == "hide_video_4" and not v.strip():
            raise ValueError("hv4_target_text is required for hide_video_4")
        return v

    @field_validator("audio_mode", "hv5_audio_mode", "hv6_audio_mode")
    @classmethod
    def validate_audio_mode(cls, v):
        valid = {
            "noise", "jitter", "combined", "psycho", "pitch", "formant",
            "notch", "room", "phase", "quantize", "dither", "all",
        }
        modes = [m.strip() for m in v.split(",")]
        for m in modes:
            if m not in valid:
                raise ValueError(f"Invalid audio mode: {m}")
        return v


def _run_pipeline_sync(job_id: str, video_path: str, config: dict):
    """Run pipeline in a separate process (sync wrapper)."""
    import sys
    import os
    # Ensure the project root is in path
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if project_root not in sys.path:
        sys.path.insert(0, project_root)

    from backend.core.job_manager import job_manager, Job
    from backend.pipeline.orchestrator import run_pipeline

    job = job_manager.get_job(job_id)
    if job is None:
        # Recreate job in this process (since it's in-process, state is shared)
        return

    # Only now, when the single worker actually starts this job, flip it to
    # PROCESSING. While it was waiting in the executor queue it stayed PENDING.
    job_manager.mark_processing(job_id)

    def progress_callback(_percent, _message):
        _check_pipeline_shutdown()

    job.config.pop("_hv7_audio_path", None)
    audio_workspace = None
    try:
        if _pipeline_shutdown_event.is_set():
            return
        if job.config.get("hide_mode") == "hide_video_7":
            audio_upload = _resolve_hv7_audio_record(
                str(job.config.get("hv7_audio_upload_id") or ""), job.owner_id
            )
            if not audio_upload.get("path") or not Path(audio_upload["path"]).is_file():
                raise FileNotFoundError("hv7_secondary_audio_missing")
            audio_workspace = tempfile.TemporaryDirectory(prefix="hv7-audio-", dir=job.job_dir)
            audio_path = Path(audio_workspace.name) / "hide-audio.mp3"
            shutil.copyfile(audio_upload["path"], audio_path)
            job.config["_hv7_audio_path"] = str(audio_path)
        run_pipeline(job, video_path, progress_callback=progress_callback)
    except PipelineShutdown:
        logger.info("Local pipeline %s stopped during server shutdown.", job_id)
    except Exception as e:
        job_manager.mark_failed(job_id, str(e))
    finally:
        job.config.pop("_hv7_audio_path", None)
        if audio_workspace is not None:
            audio_workspace.cleanup()


def apply_execution_decision(config, decision):
    config["execution_route_requested"] = decision["requested_route"]
    config["execution_route"] = decision["selected_route"]
    config["execution_policy_version"] = decision["policy_version"]
    config["execution_reasons"] = list(decision["reasons"])
    return config


def dispatch_cloud_job(
    job_id: str, module_id: str, *, attempt_id: str,
    file_size_bytes: Optional[int] = None,
):
    """Submit one cloud job and fail closed if RunPod cannot accept it."""
    worker_class = worker_class_for_module(module_id)
    result = RunPodDispatcher().submit(
        job_id, worker_class, attempt_id=attempt_id,
        file_size_bytes=file_size_bytes,
    )
    if not result.submitted:
        raise RuntimeError(f"runpod_dispatch_{result.error_code or 'request_failed'}")
    return result


def build_job_config(request: ProcessRequest, *, is_admin: bool = False) -> dict:
    """Persist narrow public contracts for modern modules."""
    config = request.model_dump()
    if request.hide_mode in {"hide_video_2", "hide_video_7"} and not is_admin:
        config.update(_NON_ADMIN_HV2_TECHNICAL_DEFAULTS)
    if request.hide_mode in {"hide_image_1", "hide_image_2"} and not is_admin:
        from backend.pipeline.orchestrator import apply_public_image_profile
        config = apply_public_image_profile(config)
    if request.hide_mode == "hide_video_7":
        config["hv7_lfe_gain_db"] = (
            request.hv7_lfe_gain_db
            if request.hv7_lfe_gain_db is not None
            else 0 if request.hv7_lfe_gain_mode == "original" else -18
        )
        config.pop("hv7_lfe_gain_mode", None)
    if request.hide_mode == "hide_video_5":
        config = {
            key: config[key]
            for key in _HV5_ALLOWED_FIELDS
            if key != "video_id"
        }
    elif request.hide_mode == "hide_video_6":
        config = {
            key: config[key]
            for key in _HV6_ALLOWED_FIELDS
            if key != "video_id"
        }
    elif request.hide_mode == "hide_video_7":
        config = {
            key: config[key]
            for key in _HV7_ALLOWED_FIELDS
            if key != "video_id" and key in config
        }
    elif request.hide_mode == "media_tools":
        config = {
            key: config[key]
            for key in _MEDIA_TOOLS_ALLOWED_FIELDS
            if key != "video_id"
        }
    if request.hv2_variation_mode != "none":
        config["_hv2_variation_seed"] = secrets.randbits(63)
    from backend.core.hv2_signature import normalize_profile_config
    config = normalize_profile_config(config)
    if request.hide_mode in {
        "hide_video_2", "hide_video_7", "hide_image_1", "hide_image_2",
    }:
        config["_required_model_capabilities"] = list(required_processor_capabilities(config))
    return config


def resolve_hv7_audio_upload(upload_id: str, user: User) -> dict:
    """Resolve a completed, owner-scoped MP3 using validated catalog facts."""
    return _resolve_hv7_audio_record(upload_id, user.id)


def _resolve_hv7_audio_record(upload_id: str, owner_id: str) -> dict:
    record = file_store.get_file(upload_id)
    if not record or not owner_id or record.get("owner_id") != owner_id:
        raise HTTPException(status_code=404, detail="Hide Audio MP3 not found")
    if record.get("state") != "available":
        raise HTTPException(status_code=400, detail="Hide Audio MP3 is not available")
    if record.get("kind") != "audio" or Path(str(record.get("filename", ""))).suffix.lower() != ".mp3":
        raise HTTPException(status_code=400, detail="Hide Audio requires an MP3 file")
    facts = (
        record.get("media_facts")
        or record.get("audio_info")
        or record.get("video_info")
        or {}
    )
    try:
        audio_streams = int(facts.get("audio_streams") or 0)
        codec = str(
            facts.get("codec")
            or facts.get("codec_name")
            or facts.get("format_name")
            or ""
        ).lower()
        valid = audio_streams > 0 and "mp3" in {
            item.strip() for item in codec.split(",")
        }
    except (TypeError, ValueError, OverflowError, AttributeError):
        valid = False
    if not valid:
        raise HTTPException(status_code=400, detail="Hide Audio MP3 has invalid audio facts")
    return record


def validate_primary_media_kind(hide_mode: str, media_kind: str) -> None:
    """Keep video-only modules from accepting image or secondary audio uploads."""
    if hide_mode == "hide_video_7" and media_kind != "video":
        raise HTTPException(
            status_code=400,
            detail="Envie um vídeo como mídia principal; o MP3 é adicionado dentro do HV7",
        )
    if media_kind == "audio":
        raise HTTPException(
            status_code=400,
            detail="Envie um vídeo como mídia principal; o MP3 é adicionado dentro do HV7",
        )


@router.post("/api/process")
async def start_processing(
    request: ProcessRequest,
    user: User = Depends(get_current_user),
    http_request: Request = None,
):
    """Start an adversarial perturbation job.

    Returns job_id for tracking progress.
    """
    # Authorization: the user must be allowed to use the requested HIDE VIDEO
    # module. Admins get all modules; regular users only their granted set.
    # This is defense-in-depth — the frontend already hides disallowed cards.
    if request.hide_mode not in user.effective_modules():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this module.",
        )

    if request.face_validation and not user.is_admin:
        raise HTTPException(
            status_code=403,
            detail="A validação facial independente é exclusiva do administrador.",
        )

    desktop_runtime = is_desktop_runtime()
    decision = resolve_execution_route(
        request.hide_mode, request.execution_route, desktop_runtime
    )
    if decision["selected_route"] == "cloud" and not USE_DISTRIBUTED_WORKERS:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Abra o HideVideo Web para executar este módulo na nuvem.",
                "decision": decision,
            },
        )
    if decision["selected_route"] == "local" and USE_DISTRIBUTED_WORKERS:
        raise HTTPException(status_code=409, detail="Local execution is unavailable on web")

    # Validate video exists
    video_meta = file_store.get_file(request.video_id)
    if not video_meta:
        raise HTTPException(status_code=404, detail=f"Video {request.video_id} not found")

    # Per-user access: only the uploader (or an admin) may process the video.
    if not user.is_admin and video_meta.get("owner_id") != user.id:
        raise HTTPException(status_code=404, detail=f"Video {request.video_id} not found")

    media_kind = video_meta.get("kind", "video")
    validate_primary_media_kind(request.hide_mode, media_kind)
    video_path = video_meta["path"]
    if request.hide_mode == "hide_video_7":
        resolve_hv7_audio_upload(str(request.hv7_audio_upload_id), user)
        if USE_DISTRIBUTED_WORKERS:
            file_store.publish_shared(str(request.hv7_audio_upload_id))

    if request.face_reference_id:
        reference = file_store.get_file(request.face_reference_id)
        if not reference or (not user.is_admin and reference.get("owner_id") != user.id):
            raise HTTPException(status_code=404, detail="Face reference not found")
        if reference.get("kind") not in {"image", "face_reference"}:
            raise HTTPException(status_code=400, detail="Invalid face reference")

    # Create job config
    config = build_job_config(request, is_admin=user.is_admin)
    try:
        idempotency_key = normalize_process_idempotency_key(
            http_request.headers.get("X-Idempotency-Key") if http_request is not None else None
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if idempotency_key:
        config["_client_request_id"] = idempotency_key
    config["_source_filename"] = video_meta.get("filename") or "video.mp4"
    if request.hide_mode == "media_tools":
        config["media_kind"] = media_kind
    apply_execution_decision(config, decision)

    if request.hide_mode in {
        "hide_video_2", "hide_video_7", "hide_image_1", "hide_image_2",
    }:
        repository = None
        if USE_DISTRIBUTED_WORKERS and config["_required_model_capabilities"]:
            from backend.models.artifact_repository import PostgresModelRepository
            from backend.persistence.database import get_database
            repository = PostgresModelRepository(get_database())
        try:
            preflight_process_capabilities(
                config, distributed=USE_DISTRIBUTED_WORKERS,
                repository=repository, model_root=None,
            )
        except ModelCapabilityUnavailable as error:
            detail = {
                "message": "A proteção selecionada ainda não está disponível neste ambiente.",
            }
            if user.is_admin:
                detail["capabilities"] = list(error.capabilities)
            raise HTTPException(status_code=409, detail=detail) from error

    # Create job (owned by the requesting user for per-user result access).
    # It starts as PENDING (queued); the single worker flips it to PROCESSING
    # only when it actually begins running.
    try:
        job = job_manager.create_job(request.video_id, config, owner_id=user.id)
    except JobQueueFull as exc:
        raise HTTPException(status_code=429, detail=str(exc))

    if getattr(job, "idempotency_reused", False):
        return {
            "job_id": job.job_id,
            "status": job.status.value,
            "message": "Processing already registered",
            "execution_route": job.config.get("execution_route", decision["selected_route"]),
            "execution_reasons": job.config.get("execution_reasons", decision["reasons"]),
            "idempotent_replay": True,
        }

    if decision["selected_route"] == "cloud":
        try:
            attempt_id = str(uuid4())
            if not job_manager.repository.prepare_runpod_attempt(
                job.job_id, attempt_id,
            ):
                raise RuntimeError("runpod_attempt_persistence_failed")
            try:
                file_size_bytes = Path(str(video_path)).stat().st_size
            except (OSError, TypeError, ValueError):
                file_size_bytes = None
            dispatch = dispatch_cloud_job(
                job.job_id,
                request.hide_mode,
                attempt_id=attempt_id,
                file_size_bytes=file_size_bytes,
            )
            if not job_manager.repository.record_runpod_request(
                job.job_id, attempt_id, dispatch.request_id,
            ):
                raise RuntimeError("runpod_request_persistence_failed")
        except RuntimeError as exc:
            job_manager.mark_failed(job.job_id, str(exc))
            raise HTTPException(
                status_code=503,
                detail={
                    "message": "O worker GPU está indisponível no momento. Tente novamente.",
                    "code": str(exc),
                },
            ) from exc
        return {
            "job_id": job.job_id,
            "status": job.status.value,
            "message": "Processing queued",
            "execution_route": decision["selected_route"],
            "execution_reasons": decision["reasons"],
            "runpod_request_id": dispatch.request_id,
        }

    # Run pipeline in the dedicated single-worker executor so only one job runs
    # at a time; additional jobs queue instead of overwhelming the machine.
    if not USE_DISTRIBUTED_WORKERS:
        loop = asyncio.get_event_loop()
        future = loop.run_in_executor(
            _pipeline_executor_for_submit(),
            _run_pipeline_sync,
            job.job_id,
            video_path,
            config,
        )

        def _on_pipeline_done(fut):
            exc = fut.exception()
            if exc:
                logger.error(f"Pipeline thread exception for job {job.job_id}: {exc}")
                job_manager.mark_failed(job.job_id, str(exc))
        future.add_done_callback(_on_pipeline_done)

    return {
        "job_id": job.job_id,
        "status": job.status.value,
        "message": "Processing queued" if USE_DISTRIBUTED_WORKERS else "Processing started",
        "execution_route": decision["selected_route"],
        "execution_reasons": decision["reasons"],
    }
