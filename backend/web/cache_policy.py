"""Fail-safe browser and edge cache policy."""

from __future__ import annotations

import re


_VERSION = re.compile(r"(?:^|&)v=[a-f0-9]{12}(?:&|$)")
_PUBLIC_ASSET = re.compile(r"^/(?:css|js|images|fonts)/")
_SENSITIVE_PREFIXES = (
    "/api/",
    "/admin",
    "/desktop",
    "/download",
    "/login",
    "/results",
    "/upload",
    "/ws",
)


def cache_control_for_request(path: str, query: str, authenticated: bool) -> str:
    """Return the one allowed cache policy for a request classification."""
    if path == "/service-worker.js":
        return "no-cache"
    if _PUBLIC_ASSET.match(path):
        if _VERSION.search(query):
            return "public, max-age=31536000, immutable"
        return "no-cache"
    if authenticated or path in {"/", "/index.html"} or path.startswith(
        _SENSITIVE_PREFIXES
    ):
        return "private, no-store"
    return "no-cache"


def edge_cache_control_for_request(path: str) -> str | None:
    """Override permissive CDN rules for executable or private responses."""
    if path == "/service-worker.js" or path in {"/", "/index.html"} or path.startswith(
        _SENSITIVE_PREFIXES
    ):
        return "no-store"
    return None
