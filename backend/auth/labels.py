"""Central label map: real model/technology names -> generic labels.

This is the ONE place to control what a non-admin user is allowed to see.
Admins receive the real names untouched. Regular users receive the generic
label from ``LABELS`` below (falling back to a safe generic if unmapped).

The values here are PLACEHOLDERS on purpose. Edit only this file to change the
public-facing wording — no other code needs to change.

Security model:
- Filtering happens on the BACKEND before responses are serialized, so real
  names never reach a non-admin client (even via DevTools / raw network).
- ``sanitize_for_user`` walks arbitrary JSON-like structures and replaces any
  occurrence (keys mapped by value, and substrings inside strings) of a real
  name with its generic label.
"""

from __future__ import annotations

from typing import Any, Dict

from backend.auth.models import User

GENERIC_PROGRESS_STAGES: tuple[tuple[int, str], ...] = (
    (90, "Finalizando o vídeo"),
    (70, "Blindando o vídeo contra análise"),
    (55, "Removendo informações sensíveis"),
    (40, "Inserindo elementos de proteção"),
    (25, "Criando informações de proteção"),
    (10, "Limpando o vídeo"),
    (0, "Preparando o vídeo"),
)

PUBLIC_ERROR_MESSAGES = {
    "content_policy_blocked": "Processamento bloqueado por conteúdo sensível.",
    "content_screening_unavailable": (
        "A verificação de segurança está temporariamente indisponível."
    ),
    "output_validation_failed": "Não foi possível validar o vídeo processado.",
    "insufficient_local_capability": (
        "Este computador não atende aos requisitos deste processamento."
    ),
    "variation_render_failed": "Não foi possível gerar esta variação.",
    "variation_validation_failed": "Não foi possível validar esta variação.",
    "insufficient_variation_disk": (
        "Não há espaço em disco suficiente para gerar as variações selecionadas."
    ),
    "variation_zip_failed": "As variações ficaram prontas, mas o arquivo ZIP não pôde ser criado.",
    "variation_processing_failed": "Não foi possível concluir esta variação.",
}

# real technical name -> generic label shown to regular users.
# EDIT THESE VALUES when you send the final wording.
LABELS: dict[str, str] = {
    # Detection / vision models
    "yolov8n": "Modelo A",
    "yolov8s": "Modelo A",
    "yolov8m": "Modelo A",
    "YOLOv8n": "Modelo A",
    "YOLOv8s": "Modelo A",
    "YOLOv8m": "Modelo A",
    "YOLOv8": "Modelo A",
    "YOLO": "Modelo A",
    "yolo": "Modelo A",
    # Vision-language
    "ViT-B/32": "Modelo B",
    "ViT-B-16": "Modelo B",
    "vit_b_16": "Modelo B",
    "RN50": "Modelo B",
    "CLIP RN50": "Modelo B",
    "CLIP ViT-B/32": "Modelo B",
    "CLIP": "Modelo B",
    "clip": "Modelo B",
    # Image classifiers
    "resnet50": "Modelo C",
    "ResNet50": "Modelo C",
    "ResNet18": "Modelo C",
    "efficientnet_b0": "Modelo C",
    "EfficientNet-B0": "Modelo C",
    "densenet121": "Modelo C",
    "DenseNet121": "Modelo C",
    "MobileNetV2": "Modelo C",
    "MobileNetV3": "Modelo C",
    # Face recognition
    "ArcFace": "Modelo D",
    "CosFace": "Modelo D",
    "AdaFace": "Modelo D",
    "ResNet34": "Modelo D",
    # OCR / text
    "DBNet": "Modelo E",
    "EAST": "Modelo E",
    "CRNN": "Modelo E",
    # Audio / speech
    "Whisper": "Modelo F",
    "whisper": "Modelo F",
    "Speech-to-Text": "Reconhecimento de Fala",
    # Attack methods / techniques
    "PGD": "Método 1",
    "pgd": "Método 1",
    "FGSM": "Método 2",
    "fgsm": "Método 2",
    "UAP": "Método 3",
    "uap": "Método 3",
}

# Generic fallback when something looks like a model/method but is unmapped.
GENERIC_FALLBACK = "Modelo"

# Longest-first so multi-word names are replaced before their sub-tokens.
_SORTED_KEYS = sorted(LABELS.keys(), key=len, reverse=True)
_SENSITIVE_RESULT_KEYS = {
    "seed", "command_summary", "admin_diagnostics", "path", "output_path",
    "output_video", "output_image", "object_key", "relative_path", "checksum", "_artifact_records",
    "artifacts", "model_validation",
}


def label_for(name: str) -> str:
    """Return the generic label for a single real name (exact match)."""
    return LABELS.get(name, name)


def _mask_string(text: str) -> str:
    """Replace any real name appearing as a substring with its generic label."""
    if not text:
        return text
    result = text
    for key in _SORTED_KEYS:
        if key in result:
            result = result.replace(key, LABELS[key])
    return result


def sanitize_value(value: Any) -> Any:
    """Recursively replace real names in an arbitrary JSON-like structure."""
    if isinstance(value, str):
        return _mask_string(value)
    if isinstance(value, dict):
        new: dict[Any, Any] = {}
        for k, v in value.items():
            # Mask string keys too (e.g. per-model result dicts keyed by name).
            new_key = _mask_string(k) if isinstance(k, str) else k
            new[new_key] = sanitize_value(v)
        return new
    if isinstance(value, list):
        return [sanitize_value(v) for v in value]
    if isinstance(value, tuple):
        return tuple(sanitize_value(v) for v in value)
    return value


def _safe_variation_entry(entry: dict) -> dict:
    safe = {}
    for key in ("index", "artifact_id", "label", "state", "filename"):
        if key in entry:
            safe[key] = sanitize_value(entry[key])
    validation = entry.get("validation")
    if isinstance(validation, dict) and "status" in validation:
        safe["validation"] = {"status": validation["status"]}
    if entry.get("error"):
        safe["error"] = PUBLIC_ERROR_MESSAGES.get(
            str(entry["error"]), "Não foi possível concluir esta variação."
        )
    return safe


def _sanitize_result_structure(value: Any) -> Any:
    if isinstance(value, dict):
        result = {}
        for key, child in value.items():
            if key in _SENSITIVE_RESULT_KEYS:
                continue
            if key == "variations" and isinstance(child, list):
                result[key] = [
                    _safe_variation_entry(item)
                    for item in child
                    if isinstance(item, dict)
                ]
            else:
                result[key] = _sanitize_result_structure(child)
        return result
    if isinstance(value, list):
        return [_sanitize_result_structure(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_sanitize_result_structure(item) for item in value)
    return value


def sanitize_for_user(value: Any, user: User | None) -> Any:
    """Return ``value`` unchanged for admins; masked for everyone else.

    ``user`` may be None (unauthenticated); treated as non-admin.
    """
    if user is not None and user.is_admin:
        return value
    return sanitize_value(_sanitize_result_structure(value))


def progress_for_user(
    *,
    percent: int | float,
    stage: str,
    message: str,
    user: User | None,
) -> dict[str, str]:
    """Return technical progress to admins and generic progress to users."""
    if user is not None and user.is_admin:
        return {"stage": stage, "message": message}

    bounded_percent = max(0, min(100, int(percent or 0)))
    generic = next(
        label
        for threshold, label in GENERIC_PROGRESS_STAGES
        if bounded_percent >= threshold
    )
    return {"stage": generic, "message": generic}


def error_for_user(error: Any, user: User | None) -> str:
    """Return raw diagnostics only to admins; expose stable copy otherwise."""
    if user is not None and user.is_admin:
        return str(error or "")
    if isinstance(error, str) and error in PUBLIC_ERROR_MESSAGES:
        return PUBLIC_ERROR_MESSAGES[error]
    return "Não foi possível concluir o processamento."
