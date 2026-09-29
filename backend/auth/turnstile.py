"""Small, fail-closed adapter for Cloudflare Turnstile verification."""

import os
from typing import Optional

import requests


VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
VERIFY_TIMEOUT_SECONDS = 4.0


def verify_turnstile_token(token: str, remote_ip: Optional[str] = None) -> bool:
    """Verify a short-lived Turnstile token without exposing secrets."""

    token = (token or "").strip()
    secret = os.environ.get("TURNSTILE_SECRET_KEY", "").strip()
    if not token or not secret:
        return False
    payload = {"secret": secret, "response": token}
    if remote_ip:
        payload["remoteip"] = remote_ip
    try:
        response = requests.post(
            VERIFY_URL,
            json=payload,
            timeout=VERIFY_TIMEOUT_SECONDS,
        )
        if not response.ok:
            return False
        result = response.json()
    except (requests.RequestException, ValueError, TypeError):
        return False
    return result.get("success") is True
