"""Authenticated, privacy-preserving execution capability and routing API."""

import os
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.config import USE_DISTRIBUTED_WORKERS
from backend.core.capabilities import build_capability_report, collect_capability_report
from backend.core.execution_policy import recommend_route
from backend.audio.asr_languages import catalogue_version, whisper_languages
from backend.audio.asr_registry import resolve_asr_readiness
from backend.core.model_paths import model_cache_root
from backend.auth.dependencies import get_current_user


router = APIRouter(prefix="/api/runtime", tags=["runtime"])


class RecommendationRequest(BaseModel):
    module_id: str = Field(pattern="^(hide_video_[1-7]|hide_image_[12])$")
    requested_route: str = Field(default="auto", pattern="^(auto|local|cloud)$")


def is_desktop_runtime():
    return bool(os.environ.get("HIDEVIDEO_DESKTOP_USER_JSON")) or not USE_DISTRIBUTED_WORKERS


def _web_report():
    return build_capability_report(
        client_type="web", cpu_count=0, memory_gib=0, disk_gib=0,
        accelerator="unknown", vram_gib=0, ffmpeg=False, encoders=[], models=[],
    )


async def runtime_capabilities(desktop_runtime=Depends(is_desktop_runtime)):
    return collect_capability_report("desktop") if desktop_runtime else _web_report()


def resolve_execution_route(
    module_id,
    requested_route,
    desktop_runtime,
    report=None,
    cloud_available=USE_DISTRIBUTED_WORKERS,
):
    capability_report = report or (
        collect_capability_report("desktop") if desktop_runtime else _web_report()
    )
    decision = recommend_route(module_id, capability_report, requested=requested_route)
    if (
        requested_route == "auto"
        and desktop_runtime
        and not cloud_available
        and decision["selected_route"] == "cloud"
    ):
        decision["selected_route"] = "local"
        decision["degraded_local"] = True
        decision["reasons"] = [
            *decision["reasons"],
            "Nuvem indisponível nesta instalação; execução local sequencial ativada.",
        ]
    if decision["selected_route"] == "unavailable":
        raise HTTPException(status_code=409, detail={
            "message": "Este computador não atende aos requisitos seguros do módulo.",
            "decision": decision,
        })
    return decision


async def runtime_recommendation(
    payload: RecommendationRequest,
    desktop_runtime=Depends(is_desktop_runtime),
):
    return resolve_execution_route(
        payload.module_id, payload.requested_route, desktop_runtime
    )


async def build_runtime_asr_catalog(model_root=None):
    root = Path(model_root) if model_root is not None else model_cache_root()
    languages = []
    for entry in whisper_languages():
        item = entry.public_dict()
        item["models"] = {
            model_id: resolve_asr_readiness(model_id, entry.code, root).public_dict()
            for model_id in ("whisper", "xlsr")
        }
        languages.append(item)
    return {
        "schema_version": 1,
        "catalogue_version": catalogue_version(),
        "languages": languages,
        "models": [
            {"id": "whisper", "label": "Whisper Base", "role": "primary"},
            {"id": "xlsr", "label": "Wav2Vec2/XLS-R CTC", "role": "validator"},
        ],
    }


async def runtime_asr_catalog(_user=Depends(get_current_user)):
    return await build_runtime_asr_catalog()


router.add_api_route("/capabilities", runtime_capabilities, methods=["GET"])
router.add_api_route("/recommend", runtime_recommendation, methods=["POST"])
router.add_api_route("/asr-catalog", runtime_asr_catalog, methods=["GET"])
