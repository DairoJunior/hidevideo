"""Fail-closed separation between local and production resources."""

from __future__ import annotations

import os
from collections.abc import Mapping
from urllib.parse import urlsplit


class EnvironmentIsolationError(RuntimeError):
    """Raised when a local process references a non-local resource."""


_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "db", "local-db"}
_LOCAL_OBJECT_HOSTS = {"localhost", "127.0.0.1", "::1", "object-store", "local-object-store"}
_LOCAL_PROXY_HOSTS = _LOCAL_HOSTS | {"local-web", "hidevideo-hv5-local"}
_DISABLED_LOCAL_FLAGS = (
    "HIDEVIDEO_DISTRIBUTED_WORKERS",
    "HIDEVIDEO_DIRECT_R2_UPLOAD",
    "HIDEVIDEO_DESKTOP_PAIRING",
)


def _reject(name: str) -> None:
    raise EnvironmentIsolationError(
        f"Local environment isolation rejected variable {name}"
    )


def _hostname(value: str) -> str:
    try:
        return (urlsplit(value).hostname or "").lower()
    except ValueError:
        return ""


def _require_local_url(name: str, value: str, allowed_hosts: set[str]) -> None:
    if not value or _hostname(value) not in allowed_hosts:
        _reject(name)


def _validate_runpod_configuration(values: Mapping[str, str]) -> None:
    endpoint_id = values.get("RUNPOD_ENDPOINT_ID", "").strip()
    api_key = values.get("RUNPOD_API_KEY", "").strip()
    if bool(endpoint_id) != bool(api_key):
        _reject("RUNPOD_ENDPOINT_ID/RUNPOD_API_KEY")


def _validate_self_hosted_configuration(values: Mapping[str, str]) -> bool:
    enabled = values.get("HIDEVIDEO_SELF_HOSTED_PROCESSING", "").strip() == "1"
    if not enabled:
        return False
    for name in ("HIDEVIDEO_DISTRIBUTED_WORKERS", "HIDEVIDEO_DIRECT_R2_UPLOAD"):
        if values.get(name, "0").strip() != "0":
            _reject(name)
    if values.get("OBJECT_STORAGE_BACKEND", "disk").strip().lower() != "disk":
        _reject("OBJECT_STORAGE_BACKEND")
    for name in (
        "R2_ENDPOINT_URL", "R2_BUCKET", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY",
    ):
        if values.get(name, "").strip():
            _reject(name)
    return True


def validate_environment(environ: Mapping[str, str] | None = None) -> None:
    """Reject production dependencies when the process is explicitly local."""

    values = os.environ if environ is None else environ
    _validate_runpod_configuration(values)
    self_hosted = _validate_self_hosted_configuration(values)
    if values.get("HIDEVIDEO_ENVIRONMENT", "").strip().lower() != "local":
        return

    _require_local_url("DATABASE_URL", values.get("DATABASE_URL", ""), _LOCAL_HOSTS)
    migration_url = values.get("MIGRATION_DATABASE_URL", "") or values.get("DATABASE_URL", "")
    _require_local_url("MIGRATION_DATABASE_URL", migration_url, _LOCAL_HOSTS)
    if not self_hosted:
        _require_local_url(
            "R2_ENDPOINT_URL", values.get("R2_ENDPOINT_URL", ""), _LOCAL_OBJECT_HOSTS
        )
    _require_local_url(
        "PUBLIC_BASE_URL", values.get("PUBLIC_BASE_URL", ""), _LOCAL_HOSTS
    )

    origins = [
        item.strip()
        for item in values.get("ADVERSARIAL_VIDEO_ALLOWED_ORIGINS", "").split(",")
        if item.strip()
    ]
    if not origins or any(_hostname(origin) not in _LOCAL_HOSTS for origin in origins):
        _reject("ADVERSARIAL_VIDEO_ALLOWED_ORIGINS")

    allowed_hosts = {
        item.strip().lower()
        for item in values.get("ADVERSARIAL_VIDEO_ALLOWED_HOSTS", "").split(",")
        if item.strip()
    }
    if not allowed_hosts or not allowed_hosts.issubset(_LOCAL_PROXY_HOSTS):
        _reject("ADVERSARIAL_VIDEO_ALLOWED_HOSTS")

    if not self_hosted and values.get("R2_BUCKET", "").strip() != "hidevideo-local":
        _reject("R2_BUCKET")
    if values.get("AUTH_COOKIE_SECURE", "").strip() != "0":
        _reject("AUTH_COOKIE_SECURE")
    for name in _DISABLED_LOCAL_FLAGS:
        if values.get(name, "").strip() != "0":
            _reject(name)
