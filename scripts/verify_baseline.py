#!/usr/bin/env python3
"""Collect a secret-safe runtime baseline for stability comparisons."""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
from pathlib import Path
from typing import Mapping


ROOT = Path(__file__).resolve().parents[1]
SENSITIVE_MARKERS = ("SECRET", "PASSWORD", "TOKEN", "KEY", "DATABASE_URL", "DSN")
TRACKED_ENVIRONMENT = (
    "HIDEVIDEO_ENV",
    "DATABASE_URL",
    "R2_ENDPOINT_URL",
    "R2_BUCKET",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
)


def _command(*args: str) -> str | None:
    try:
        completed = subprocess.run(
            args,
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return completed.stdout.strip() or completed.stderr.strip() or None


def _safe_environment(environ: Mapping[str, str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for name in TRACKED_ENVIRONMENT:
        if name not in environ:
            continue
        result[name] = (
            "[REDACTED]"
            if any(marker in name.upper() for marker in SENSITIVE_MARKERS)
            else environ[name]
        )
    return result


def collect_report(environ: Mapping[str, str] | None = None) -> dict[str, object]:
    source = os.environ if environ is None else environ
    report: dict[str, object] = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "git_revision": _command("git", "rev-parse", "HEAD"),
        "ffmpeg": _command("ffmpeg", "-version"),
        "environment": _safe_environment(source),
    }
    try:
        import torch

        report["torch"] = {
            "version": torch.__version__,
            "cuda_available": torch.cuda.is_available(),
            "cuda_version": torch.version.cuda,
            "mps_available": bool(
                hasattr(torch.backends, "mps") and torch.backends.mps.is_available()
            ),
        }
    except (ImportError, RuntimeError) as exc:
        report["torch"] = {"available": False, "reason": type(exc).__name__}
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", type=Path, help="write the report to this path")
    args = parser.parse_args()
    report = collect_report()
    rendered = json.dumps(report, indent=2, sort_keys=True)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(rendered + "\n", encoding="utf-8")
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
