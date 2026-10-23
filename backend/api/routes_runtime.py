"""Authenticated, privacy-preserving execution capability and routing API."""

import os

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from backend.auth.dependencies import get_current_user
from backend.auth.models import User
from backend.config import SELF_HOSTED_PROCESSING_ENABLED, USE_DISTRIBUTED_WORKERS
from backend.core.capabilities import build_capability_report, collect_capability_report
from backend.core.execution_policy import recommend_route
from backend.models.worker_readiness import preflight_process_capabilities


router = APIRouter(prefix="/api/runtime", tags=["runtime"])
PUBLIC_IMAGE_MODES = ("hide_image_1", "hide_image_2")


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


def build_public_module_availability(
    user: User, *, distributed: bool, repository, model_root,
    dispatch_ready: bool = True,
) -> dict:
    """Return a deliberately small, fail-closed public readiness contract.

    The response never exposes model names, filesystem paths, worker identities,
    hardware details, or internal errors.  A mode is runnable only when the user
    is entitled to it and the exact processing preflight succeeds now.
    """
    enabled = set(user.effective_modules())
    modules = {}
    for mode in PUBLIC_IMAGE_MODES:
        if mode not in enabled:
            modules[mode] = {"runnable": False, "reason": "not_enabled"}
            continue
        if distributed and not dispatch_ready:
            modules[mode] = {
                "runnable": False,
                "reason": "temporarily_unavailable",
            }
            continue
        try:
            preflight_process_capabilities(
                {"hide_mode": mode},
                distributed=distributed,
                repository=repository,
                model_root=model_root,
            )
        except Exception:  # availability checks must fail closed without leaking internals
            modules[mode] = {
                "runnable": False,
                "reason": "temporarily_unavailable",
            }
        else:
            modules[mode] = {"runnable": True, "reason": "ready"}
    return {"schema_version": 1, "modules": modules}


async def public_module_availability(
    response: Response,
    user: User = Depends(get_current_user),
):
    repository = None
    dispatch_ready = True
    if USE_DISTRIBUTED_WORKERS:
        try:
            from backend.models.artifact_repository import PostgresModelRepository
            from backend.persistence.database import get_database
            from backend.runpod.dispatcher import RunPodDispatcher
            repository = PostgresModelRepository(get_database())
            dispatch_ready = RunPodDispatcher().serverless_bridge_ready
        except Exception:
            # The builder below will report both modes as temporarily unavailable.
            repository = None
            dispatch_ready = False
    response.headers["Cache-Control"] = "no-store"
    return build_public_module_availability(
        user,
        distributed=USE_DISTRIBUTED_WORKERS,
        repository=repository,
        model_root=None,
        dispatch_ready=dispatch_ready,
    )


router.add_api_route("/capabilities", runtime_capabilities, methods=["GET"])
router.add_api_route("/recommend", runtime_recommendation, methods=["POST"])
router.add_api_route(
    "/module-availability", public_module_availability, methods=["GET"],
)
