"""Small, fail-closed client for dispatching queued jobs to RunPod."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Mapping

import requests

from backend.runpod.bridge import make_claim

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DispatchResult:
    submitted: bool
    request_id: str | None = None
    error_code: str | None = None


class RunPodDispatcher:
    """Submit one job request without ever exposing the API key to callers."""

    def __init__(self, environ: Mapping[str, str] | None = None) -> None:
        values = os.environ if environ is None else environ
        self.endpoint_id = values.get("RUNPOD_ENDPOINT_ID", "").strip()
        self.api_key = values.get("RUNPOD_API_KEY", "").strip()
        self.timeout = _bounded_float(values.get("RUNPOD_DISPATCH_TIMEOUT_SECONDS", "10"), 10.0, 1.0, 60.0)
        self.retries = _bounded_int(values.get("RUNPOD_DISPATCH_RETRIES", "2"), 2, 0, 5)
        self.bridge_url = values.get("RUNPOD_BRIDGE_URL", "").strip().rstrip("/")
        self.bridge_secret = values.get("RUNPOD_BRIDGE_SIGNING_SECRET", "").strip()

    def submit(self, job_id: str, worker_class: str = "model-lab") -> DispatchResult:
        if not self.endpoint_id and not self.api_key:
            return DispatchResult(False, error_code="disabled")
        if not self.endpoint_id or not self.api_key:
            logger.error("RunPod dispatch is misconfigured for endpoint %s", self.endpoint_id or "<missing>")
            return DispatchResult(False, error_code="misconfigured")

        url = f"https://api.runpod.ai/v2/{self.endpoint_id}/run"
        payload_data = {"job_id": str(job_id), "worker_class": str(worker_class)}
        if self.bridge_url and self.bridge_secret:
            payload_data.update({
                "bridge_url": self.bridge_url,
                "bridge_token": make_claim(self.bridge_secret, job_id, worker_class),
            })
        payload = {"input": payload_data}
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        for attempt in range(self.retries + 1):
            try:
                response = requests.post(url, headers=headers, json=payload, timeout=self.timeout)
                response.raise_for_status()
                request_id = response.json().get("id")
                if not request_id:
                    return DispatchResult(False, error_code="invalid_response")
                return DispatchResult(True, request_id=str(request_id))
            except (requests.Timeout, requests.ConnectionError) as exc:
                if attempt < self.retries:
                    logger.warning("RunPod dispatch retry %d for endpoint %s", attempt + 1, self.endpoint_id)
                    continue
                logger.error("RunPod dispatch timed out for endpoint %s", self.endpoint_id)
            except requests.RequestException:
                logger.error("RunPod dispatch failed for endpoint %s", self.endpoint_id)
            return DispatchResult(False, error_code="request_failed")
        return DispatchResult(False, error_code="request_failed")


def _bounded_float(value: str, default: float, lower: float, upper: float) -> float:
    try:
        return min(upper, max(lower, float(value)))
    except (TypeError, ValueError):
        return default


def _bounded_int(value: str, default: int, lower: int, upper: int) -> int:
    try:
        return min(upper, max(lower, int(value)))
    except (TypeError, ValueError):
        return default
