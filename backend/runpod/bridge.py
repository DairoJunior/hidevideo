"""Signed control-plane bridge between the Contabo API and a RunPod worker."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any


def make_claim(secret: str, job_id: str, worker_class: str, ttl: int = 1800) -> str:
    expires = int(time.time()) + max(60, int(ttl))
    body = json.dumps({"job_id": str(job_id), "worker_class": str(worker_class), "exp": expires}, separators=(",", ":"), sort_keys=True)
    encoded = body.encode()
    digest = hmac.new(secret.encode(), encoded, hashlib.sha256).hexdigest()
    return f"{body}.{digest}"


def verify_claim(secret: str, token: str, job_id: str) -> dict[str, Any] | None:
    try:
        body, digest = str(token).rsplit(".", 1)
        expected = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(digest, expected):
            return None
        claim = json.loads(body)
        if str(claim.get("job_id")) != str(job_id) or int(claim.get("exp", 0)) < int(time.time()):
            return None
        return claim
    except (ValueError, TypeError, json.JSONDecodeError):
        return None
