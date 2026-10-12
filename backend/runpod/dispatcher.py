"""Small fail-closed client for dispatching one job to RunPod Serverless."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Mapping

import requests

from backend.runpod.bridge import make_claim

logger = logging.getLogger(__name__)

_GPU_VIDEO_MODULES = {"hide_video_2", "hide_video_7"}
_MODEL_MODULES = {
    "hide_video_1", "hide_video_3", "hide_video_4", "hide_video_5",
    "hide_image_1", "hide_image_2",
}


def worker_class_for_module(module_id: str) -> str:
    if module_id in _GPU_VIDEO_MODULES:
        return "gpu-video"
    if module_id in _MODEL_MODULES:
        return "model-lab"
    return "cpu-video"


@dataclass(frozen=True)
class DispatchResult:
    submitted: bool
    request_id: str | None = None
    error_code: str | None = None


class RunPodDispatcher:
    def __init__(self, environ: Mapping[str, str] | None = None) -> None:
        values = os.environ if environ is None else environ
        self.endpoint_id = values.get("RUNPOD_ENDPOINT_ID", "").strip()
        self.large_endpoint_id = values.get("RUNPOD_LARGE_ENDPOINT_ID", "").strip()
        self.large_file_threshold_bytes = _bounded_int(
            values.get("RUNPOD_LARGE_FILE_THRESHOLD_BYTES", str(100 * 1024 * 1024)),
            100 * 1024 * 1024,
            1,
            1024 * 1024 * 1024 * 1024,
        )
        self.api_key = values.get("RUNPOD_API_KEY", "").strip()
        self.bridge_url = values.get("RUNPOD_BRIDGE_URL", "").strip().rstrip("/")
        self.bridge_secret = values.get("RUNPOD_BRIDGE_SIGNING_SECRET", "").strip()
        self.timeout = _bounded_float(values.get("RUNPOD_DISPATCH_TIMEOUT_SECONDS", "10"), 10.0, 1.0, 60.0)
        self.retries = _bounded_int(values.get("RUNPOD_DISPATCH_RETRIES", "2"), 2, 0, 5)

    @property
    def serverless_bridge_ready(self) -> bool:
        """Whether jobs can be dispatched and securely call back with results."""
        return bool(
            self.endpoint_id
            and self.api_key
            and self.bridge_url
            and self.bridge_secret
        )

    def submit(
        self, job_id: str, worker_class: str, *, file_size_bytes: int | None = None
    ) -> DispatchResult:
        endpoint_id = self._endpoint_for(file_size_bytes)
        if not endpoint_id and not self.api_key:
            return DispatchResult(False, error_code="disabled")
        if not endpoint_id or not self.api_key:
            logger.error("RunPod dispatch is misconfigured for endpoint %s", endpoint_id or "<missing>")
            return DispatchResult(False, error_code="misconfigured")
        if bool(self.bridge_url) != bool(self.bridge_secret):
            logger.error("RunPod bridge configuration is incomplete")
            return DispatchResult(False, error_code="misconfigured")

        payload_data = {"job_id": str(job_id), "worker_class": str(worker_class)}
        if self.bridge_url:
            payload_data.update({
                "bridge_url": self.bridge_url,
                "bridge_token": make_claim(self.bridge_secret, job_id, worker_class),
            })
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        url = f"https://api.runpod.ai/v2/{endpoint_id}/run"
        for attempt in range(self.retries + 1):
            try:
                response = requests.post(
                    url, headers=headers, json={"input": payload_data}, timeout=self.timeout
                )
                response.raise_for_status()
                request_id = response.json().get("id")
                if not request_id:
                    return DispatchResult(False, error_code="invalid_response")
                return DispatchResult(True, request_id=str(request_id))
            except (requests.Timeout, requests.ConnectionError):
                if attempt < self.retries:
                    logger.warning("RunPod dispatch retry %d for endpoint %s", attempt + 1, endpoint_id)
                    continue
            except (requests.RequestException, ValueError):
                pass
            logger.error("RunPod dispatch failed for endpoint %s", endpoint_id)
            return DispatchResult(False, error_code="request_failed")
        return DispatchResult(False, error_code="request_failed")

    def _endpoint_for(self, file_size_bytes: int | None) -> str:
        if (
            self.large_endpoint_id
            and file_size_bytes is not None
            and file_size_bytes > self.large_file_threshold_bytes
        ):
            return self.large_endpoint_id
        return self.endpoint_id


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
