"""Public Hubla webhook ingress and authenticated billing APIs."""

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from backend.billing.hubla import MAX_WEBHOOK_BYTES, HublaSettings
from backend.billing.hubla_service import HublaWebhookService
from backend.persistence.database import get_database


router = APIRouter(tags=["billing"])


def _hubla_service():
    try:
        return HublaWebhookService.from_database(
            get_database(),
            HublaSettings.from_env(),
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Billing integration unavailable") from exc


@router.post("/api/billing/hubla/webhook")
async def receive_hubla_webhook(
    request: Request,
    service: HublaWebhookService = Depends(_hubla_service),
):
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > MAX_WEBHOOK_BYTES:
                raise HTTPException(status_code=413, detail="Payload too large")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid content length") from exc
    body = await request.body()
    if len(body) > MAX_WEBHOOK_BYTES:
        raise HTTPException(status_code=413, detail="Payload too large")
    try:
        return await run_in_threadpool(
            service.handle,
            body=body,
            token=request.headers.get("x-hubla-token", ""),
            idempotency_key=request.headers.get("x-hubla-idempotency", ""),
        )
    except ValueError as exc:
        reason = str(exc)
        status = 401 if reason == "invalid_authentication" else 400
        raise HTTPException(status_code=status, detail="Invalid webhook") from exc
