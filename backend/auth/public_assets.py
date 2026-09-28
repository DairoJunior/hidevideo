"""Serve public assets without exposing role-filtered page templates."""
from pathlib import Path

from starlette.staticfiles import StaticFiles


class PublicAssets(StaticFiles):
    def lookup_path(self, path):
        # Check the resolved path, not the raw URL: dot segments and symlinks
        # must not bypass the authenticated HTML routes in main.py.
        full_path, stat = super().lookup_path(path)
        if Path(full_path).suffix.lower() in {".html", ".htm"}:
            return "", None
        return full_path, stat
