"""Authenticated, privacy-preserving execution capability and routing API."""

import os

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.config import SELF_HOSTED_PROCESSING_ENABLED, USE_DISTRIBUTED_WORKERS
from backend.core.capabilities import build_capability_report, collect_capability_report
from backend.core.execution_policy import recommend_route


router = APIRouter(prefix="/api/runtime", tags=["runtime"])


class RecommendationRequest(BaseModel):
    module_id: str = Field(pattern="^(hide_video_[1-7]|hide_image_[12]|media_tools)$")
    requested_route: str = Field(default="auto", pattern="^(auto|local|cloud)$")


def is_desktop_runtime():
    return (
        bool(os.environ.get("HIDEVIDEO_DESKTOP_USER_JSON"))
        or SELF_HOSTED_PROCESSING_ENABLED
        or not USE_DISTRIBUTED_WORKERS
    )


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
    self_hosted=SELF_HOSTED_PROCESSING_ENABLED,
):
    capability_report = report or (
        collect_capability_report("desktop") if desktop_runtime else _web_report()
    )
    decision = recommend_route(module_id, capability_report, requested=requested_route)
    if self_hosted and requested_route == "cloud":
        raise HTTPException(status_code=409, detail={
            "message": "A instalação auto-hospedada processa somente neste servidor.",
            "code": "self_hosted_cloud_disabled",
        })
    if self_hosted and decision["selected_route"] in {"cloud", "unavailable"}:
        raise HTTPException(status_code=409, detail={
            "message": "Este servidor ainda não atende aos requisitos deste módulo.",
            "code": "self_hosted_runtime_unavailable",
            "decision": decision,
        })
    if (
        requested_route == "auto"
        and desktop_runtime
        and not cloud_available
        and not self_hosted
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


router.add_api_route("/capabilities", runtime_capabilities, methods=["GET"])
router.add_api_route("/recommend", runtime_recommendation, methods=["POST"])
