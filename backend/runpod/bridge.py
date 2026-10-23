"""Signed, single-job claims used by the RunPod bridge."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from typing import Any


def make_claim(
    secret: str, job_id: str, worker_class: str, attempt_id: str, ttl: int = 14400,
) -> str:
    if not secret.strip():
        raise ValueError("bridge secret is required")
    body = json.dumps(
        {
            "attempt_id": str(uuid.UUID(str(attempt_id))),
            "exp": int(time.time()) + max(60, int(ttl)),
            "job_id": str(job_id),
            "worker_class": str(worker_class),
        },
        separators=(",", ":"),
        sort_keys=True,
    )
    digest = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{digest}"


def verify_claim(secret: str, token: str, job_id: str) -> dict[str, Any] | None:
    try:
        body, digest = str(token).rsplit(".", 1)
        expected = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(digest, expected):
            return None
        claim = json.loads(body)
        if str(claim.get("job_id")) != str(job_id):
            return None
        claim["attempt_id"] = str(uuid.UUID(str(claim.get("attempt_id", ""))))
        if int(claim.get("exp", 0)) < int(time.time()):
            return None
        if not str(claim.get("worker_class", "")).strip():
            return None
        return claim
    except (ValueError, TypeError, json.JSONDecodeError):
        return None
