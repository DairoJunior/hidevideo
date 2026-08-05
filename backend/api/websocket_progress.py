"""WebSocket endpoint for real-time progress updates."""

import asyncio
import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.auth import settings
from backend.auth.security import decode_token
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
    if not token or not decode_token(token):
        await websocket.close(code=1008)  # policy violation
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
            if current_percent != last_percent or status in ("completed", "failed"):
                msg = {
                    "job_id": job_id,
                    "status": status,
                    "percent": current_percent,
                    "stage": job.progress.stage,
                    "frame_current": job.progress.frame_current,
                    "frame_total": job.progress.frame_total,
                    "message": job.progress.message,
                }

                if status == "failed":
                    msg["error"] = job.error

                await websocket.send_json(msg)
                last_percent = current_percent

            # Stop if job is done
            if status in ("completed", "failed"):
                break

            # Poll interval
            await asyncio.sleep(0.5)

    except WebSocketDisconnect:
        pass
    except Exception:
        pass
