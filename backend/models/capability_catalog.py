"""Declarative processor requirements and independent validation models."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class ModelCapability:
    id: str
    role: Literal["processor", "validator", "auditor"]
    provider: str
    model_id: str
    artifacts: tuple[str, ...]
    modules: tuple[str, ...]
    runtime_dependencies: tuple[str, ...] = ()
    device_classes: tuple[str, ...] = ("cpu", "gpu")
    required_by_default: bool = False
    enabled: bool = True
    disabled_reason: str = "capability_disabled"
    license_note: str = ""


@dataclass(frozen=True)
class CapabilityStatus:
    capability_id: str
    role: str
    provider: str
    model_id: str
    state: Literal["ready", "missing", "incompatible", "disabled", "optional"]
    reason: str = ""


CAPABILITIES: dict[str, ModelCapability] = {
    "yolo_classifier": ModelCapability(
        id="yolo_classifier", role="processor", provider="ultralytics",
        model_id="yolov8n", artifacts=("yolo/yolov8n.pt",),
        modules=("hide_video_1", "hide_image_1"),
        runtime_dependencies=("ultralytics",),
    ),
    "clip_classifier": ModelCapability(
        id="clip_classifier", role="processor", provider="openai-clip",
        model_id="ViT-B/32", artifacts=("clip/ViT-B-32.pt",),
        modules=("hide_video_1", "hide_image_1"),
        runtime_dependencies=("clip",),
    ),
    "ocr_processor": ModelCapability(
        id="ocr_processor", role="processor", provider="pytorch",
        model_id="dbnet-resnet18", artifacts=("ocr/dbnet_resnet18.pt",),
        modules=("hide_video_2", "hide_video_7", "hide_image_2"),
    ),
    "face_processor": ModelCapability(
        id="face_processor", role="processor", provider="pytorch",
        model_id="arcface-r50",
        artifacts=("face/arcface_r50.pt", "face/face_detector.pt"),
        modules=("hide_video_2", "hide_video_7", "hide_image_2"),
        license_note="Review licenses for pretrained face artifacts before deployment.",
    ),
    "face_ensemble_processor": ModelCapability(
        id="face_ensemble_processor", role="processor", provider="pytorch",
        model_id="cosface-r34+adaface-mbv3",
        artifacts=("face/cosface_r34.pt", "face/adaface_mbv3.pt"),
        modules=("hide_video_2", "hide_video_7", "hide_image_2"),
        license_note="Review licenses for pretrained face artifacts before deployment.",
    ),
    "content_classifier_processor": ModelCapability(
        id="content_classifier_processor", role="processor", provider="pytorch",
        model_id="nsfw-mobilenetv2", artifacts=("nsfw/nsfw_mobilenetv2.pt",),
        modules=("hide_video_2", "hide_video_7", "hide_image_2"),
    ),
    "vision_semantic_validator": ModelCapability(
        id="vision_semantic_validator", role="validator", provider="transformers",
        model_id="google/siglip2-base-patch16-384",
        artifacts=("siglip2/model.safetensors", "siglip2/config.json"),
        modules=("hide_video_2", "hide_video_7"),
        enabled=False, disabled_reason="runtime_not_integrated",
    ),
    "ocr_validator": ModelCapability(
        id="ocr_validator", role="validator", provider="paddleocr",
        model_id="PP-OCRv5",
        artifacts=("ppocrv5/inference.pdiparams", "ppocrv5/inference.yml"),
        modules=("hide_video_2", "hide_video_7"),
        enabled=False, disabled_reason="runtime_not_integrated",
    ),
    "face_validator": ModelCapability(
        id="face_validator", role="validator", provider="onnxruntime",
        model_id="insightface/antelopev2",
        artifacts=(
            "insightface/antelopev2/glintr100.onnx",
            "insightface/antelopev2/scrfd_10g_bnkps.onnx",
        ),
        modules=("hide_video_2", "hide_video_7"),
        runtime_dependencies=("insightface", "onnxruntime"),
        license_note="InsightFace use authorized by the operator for this deployment.",
    ),
    "speech_validator": ModelCapability(
        id="speech_validator", role="validator", provider="whisper",
        model_id="whisper-large-v3-turbo", artifacts=("whisper/turbo.pt",),
        modules=("hide_video_2", "hide_video_7"),
        enabled=False, disabled_reason="runtime_not_integrated",
    ),
    "audio_semantic_validator": ModelCapability(
        id="audio_semantic_validator", role="validator", provider="laion_clap",
        model_id="laion-clap",
        artifacts=("clap/music_audioset_epoch_15_esc_90.14.pt",),
        modules=("hide_video_2", "hide_video_7"),
        enabled=False, disabled_reason="runtime_not_integrated",
    ),
    "video_temporal_validator": ModelCapability(
        id="video_temporal_validator", role="validator", provider="pytorch",
        model_id="V-JEPA 2", artifacts=(),
        modules=("hide_video_2", "hide_video_7"), enabled=False,
        disabled_reason="runtime_not_integrated",
    ),
    "multimodal_auditor": ModelCapability(
        id="multimodal_auditor", role="auditor", provider="transformers",
        model_id="Qwen2.5-Omni", artifacts=(),
        modules=("hide_video_2", "hide_video_7"), enabled=False,
        disabled_reason="runtime_not_integrated",
    ),
}


def required_processor_capabilities(config: Mapping[str, object]) -> tuple[str, ...]:
    """Require only processor options explicitly selected by the caller."""
    hide_mode = config.get("hide_mode")
    if hide_mode == "hide_image_1":
        return "yolo_classifier", "clip_classifier"
    if hide_mode == "hide_image_2":
        required = [
            "face_processor", "ocr_processor", "content_classifier_processor",
        ]
        if config.get("face_ensemble", False):
            required.append("face_ensemble_processor")
        return tuple(required)
    return tuple(
        capability_id
        for option, capability_id in (
            ("ocr_attack", "ocr_processor"),
            ("face_attack", "face_processor"),
            ("face_ensemble", "face_ensemble_processor"),
            ("nsfw_attack", "content_classifier_processor"),
        )
        if config.get(option, False)
    )
