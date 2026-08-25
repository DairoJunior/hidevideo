"""WebSocket endpoint for real-time progress updates."""

import asyncio
import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.auth import settings
from backend.auth.security import decode_token
from backend.auth.dependencies import get_user_repository
from backend.auth.labels import error_for_user, progress_for_user
from backend.core.job_manager import job_manager

router = APIRouter()


@router.websocket("/ws/progress/{job_id}")
async def websocket_progress(websocket: WebSocket, job_id: str):
    """Stream job progress updates via WebSocket.

    Requires a valid session cookie (the same httpOnly cookie set at login);
    unauthenticated connections are closed immediately.

    Sends JSON messages: {percent, stage, status, frame_current, frame_total}
    """
    token = websocket.cookies.get(settings.COOKIE_NAME)
    payload = decode_token(token) if token else None
    if not payload:
        await websocket.close(code=1008)  # policy violation
        return

    # Per-user access: only the job's owner (or an admin) may watch its
    # progress. The token carries the user id (``sub``) and role, so we can
    # enforce this without a repository lookup.
    requester_id = payload.get("sub")
    requester = get_user_repository().get_by_id(requester_id or "")
    if not requester or not requester.active:
        await websocket.close(code=1008)
        return
    is_admin = requester.is_admin
    owned_job = job_manager.get_job(job_id)
    if owned_job is None or (not is_admin and owned_job.owner_id != requester_id):
        await websocket.close(code=1008)  # policy violation (no id probing)
        return

    await websocket.accept()

    try:
        last_percent = -1

        while True:
            job = job_manager.get_job(job_id)

            if job is None:
                await websocket.send_json({
                    "error": f"Job {job_id} not found",
                    "status": "not_found",
                })
                break

            current_percent = job.progress.percent
            status = job.status.value

            # Send update if progress changed
            if current_percent != last_percent or status in ("completed", "failed", "blocked"):
                visible_progress = progress_for_user(
                    percent=current_percent,
                    stage=job.progress.stage,
                    message=job.progress.message,
                    user=requester,
                )
                msg = {
                    "job_id": job_id,
                    "status": status,
                    "percent": current_percent,
                    "stage": visible_progress["stage"],
                    "frame_current": job.progress.frame_current,
                    "frame_total": job.progress.frame_total,
                    "message": visible_progress["message"],
                }

                if status in ("failed", "blocked"):
                    # `error_for_user` is stricter than masking: a non-admin
                    # gets a whitelisted message or a generic one, never the
                    # raw text. A reason like "model_artifact_missing:yolov8n.pt"
                    # would otherwise hand over the model name even masked,
                    # because the shape of it is informative on its own.
                    msg["error"] = error_for_user(job.error, requester)

                await websocket.send_json(msg)
                last_percent = current_percent

            # Stop if job is done
            if status in ("completed", "failed", "blocked"):
                break

            # Poll interval
            await asyncio.sleep(0.5)

    except WebSocketDisconnect:
        pass
    except Exception:
        pass
