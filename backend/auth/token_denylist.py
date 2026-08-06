"""Server-side token revocation (denylist) for logout.

Sessions use stateless HS256 tokens, so a token stays valid until it expires
even after logout. To make logout actually invalidate a session, each token
carries a unique id (``jti``). On logout we record that ``jti`` here; the
token verifier (``security.decode_token``) rejects any token whose ``jti`` is
listed.

Storage is a small JSON file under the git-ignored ``auth/data`` directory,
mapping ``jti -> exp`` (the token's own expiry). Entries whose ``exp`` has
already passed are pruned automatically, so the file never grows unbounded.
"""

from __future__ import annotations

import json
import os
import stat
import threading
import time
from typing import Dict

from backend.auth import settings

_REVOKED_FILE = settings.AUTH_DATA_DIR / "revoked_tokens.json"
_lock = threading.Lock()
_cache: Dict[str, int] = {}
_loaded = False


def _load() -> None:
    global _loaded
    if _loaded:
        return
    try:
        raw = json.loads(_REVOKED_FILE.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            _cache.update({str(k): int(v) for k, v in raw.items()})
    except (FileNotFoundError, ValueError, OSError):
        pass
    _loaded = True


def _prune_locked(now: int) -> None:
    expired = [jti for jti, exp in _cache.items() if exp <= now]
    for jti in expired:
        _cache.pop(jti, None)


def _persist_locked() -> None:
    try:
        _REVOKED_FILE.write_text(json.dumps(_cache), encoding="utf-8")
        try:
            os.chmod(_REVOKED_FILE, stat.S_IRUSR | stat.S_IWUSR)  # 0600
        except OSError:
            pass
    except OSError:
        pass


def revoke(jti: str, exp: int) -> None:
    """Mark a token id as revoked until its own expiry ``exp`` (unix seconds)."""
    if not jti:
        return
    with _lock:
        _load()
        now = int(time.time())
        _prune_locked(now)
        _cache[jti] = int(exp)
        _persist_locked()


def is_revoked(jti: str) -> bool:
    """Return True if ``jti`` is currently revoked (and not yet expired)."""
    if not jti:
        return False
    with _lock:
        _load()
        exp = _cache.get(jti)
        if exp is None:
            return False
        if exp <= int(time.time()):
            # Expired anyway; drop it lazily.
            _cache.pop(jti, None)
            return False
        return True
