"""Early ASGI authentication and upload limits for the RunPod bridge."""

from __future__ import annotations

import json
import os
import re
from typing import Optional

from backend.runpod.bridge import verify_claim


BRIDGE_PATH_PREFIX = "/api/internal/runpod/"
DEFAULT_MAX_MULTIPART_BYTES = 4 * 1024**3
_JOB_PATH = re.compile(r"^/api/internal/runpod/jobs/([^/]+)(?:/.*)?$")


def _configured_max_multipart_bytes() -> int:
    try:
        configured = int(os.environ.get("RUNPOD_BRIDGE_MAX_MULTIPART_BYTES", ""))
    except ValueError:
        return DEFAULT_MAX_MULTIPART_BYTES
    return configured if configured > 0 else DEFAULT_MAX_MULTIPART_BYTES


async def _json_response(send, status: int, detail: str) -> None:
    body = json.dumps({"detail": detail}, separators=(",", ":")).encode("utf-8")
    await send({
        "type": "http.response.start",
        "status": status,
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
            (b"cache-control", b"no-store"),
        ],
    })
    await send({"type": "http.response.body", "body": body})


class RunPodBridgeGuardMiddleware:
    """Reject unauthorized or oversized bridge requests before reading a body."""

    def __init__(
        self,
        app,
        *,
        signing_secret: Optional[str] = None,
        max_multipart_bytes: Optional[int] = None,
    ) -> None:
        self.app = app
        self.signing_secret = (
            os.environ.get("RUNPOD_BRIDGE_SIGNING_SECRET", "").strip()
            if signing_secret is None
            else str(signing_secret).strip()
        )
        self.max_multipart_bytes = (
            _configured_max_multipart_bytes()
            if max_multipart_bytes is None
            else int(max_multipart_bytes)
        )
        if self.max_multipart_bytes <= 0:
            raise ValueError("max_multipart_bytes must be positive")

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path") or "")
        if not path.startswith(BRIDGE_PATH_PREFIX):
            await self.app(scope, receive, send)
            return

        match = _JOB_PATH.fullmatch(path)
        if match is None:
            await _json_response(send, 401, "invalid_bridge_token")
            return
        job_id = match.group(1)

        headers: dict[bytes, list[bytes]] = {}
        for raw_name, raw_value in scope.get("headers", ()):
            headers.setdefault(raw_name.lower(), []).append(raw_value)

        token_values = headers.get(b"x-hidevideo-bridge-token", [])
        if len(token_values) > 1:
            await _json_response(send, 400, "duplicate_bridge_header")
            return
        token = token_values[0].decode("latin1") if token_values else ""
        claim = (
            verify_claim(self.signing_secret, token, job_id)
            if self.signing_secret
            else None
        )
        if not claim:
            await _json_response(send, 401, "invalid_bridge_token")
            return

        content_types = headers.get(b"content-type", [])
        if len(content_types) > 1:
            await _json_response(send, 400, "duplicate_bridge_header")
            return
        is_multipart_post = (
            str(scope.get("method", "")).upper() == "POST"
            and len(content_types) == 1
            and content_types[0].decode("latin1").lower().startswith("multipart/form-data")
        )
        if is_multipart_post:
            length_values = headers.get(b"content-length", [])
            if not length_values:
                await _json_response(send, 411, "content_length_required")
                return
            if len(length_values) != 1:
                await _json_response(send, 400, "invalid_content_length")
                return
            raw_length = length_values[0]
            if not raw_length or not raw_length.isdigit() or int(raw_length) <= 0:
                await _json_response(send, 400, "invalid_content_length")
                return
            content_length = int(raw_length)
            if content_length > self.max_multipart_bytes:
                await _json_response(send, 413, "bridge_payload_too_large")
                return

        await self.app(scope, receive, send)
