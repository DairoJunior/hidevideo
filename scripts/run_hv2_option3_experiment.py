#!/usr/bin/env python3
"""Generate and compare an HV2 lossless master and an H.264 delivery copy."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import time
from pathlib import Path

from backend.attacks.lsb_attack import LSBAttack
from backend.core.ffmpeg_path import get_ffmpeg
from backend.core.video_io import get_video_info
from backend.pipeline.hv2_delivery import (
    build_hv2_delivery_from_master_command,
    reconstruct_hv2_streaming,
    validate_hv2_delivery,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()

    source = args.source.resolve()
    output_dir = args.output_dir.resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    output_dir.mkdir(parents=True, exist_ok=False)

    stem = source.stem
    master = output_dir / f"{stem}-HV2-master-lossless.mkv"
    delivery = output_dir / f"{stem}-HV2-entrega-h264.mp4"
    report_path = output_dir / f"{stem}-HV2-comparacao.json"
    started = time.monotonic()

    info = get_video_info(str(source))
    attack = LSBAttack(
        mode="cloak",
        intensity=0.8,
        target_bias=0.35,
        dark_threshold=64,
        affect_bits=1,
        seed=22,
    )

    def progress(percent: float, message: str) -> None:
        print(f"PROGRESS {percent:6.2f}% {message}", flush=True)

    _, intended_samples, sample_indices = reconstruct_hv2_streaming(
        video_path=str(source),
        output_path=str(master),
        fps=float(info["fps"]),
        apply_fn=lambda frame: attack.perturb_frames([frame])[0],
        original_video_path=str(source),
        progress_callback=progress,
        progress_base=0,
        progress_range=82,
        sample_limit=12,
        video_profile="lossless",
    )
    master_validation = validate_hv2_delivery(
        original_path=str(source),
        output_path=str(master),
        sample_indices=sample_indices,
        intended_samples=intended_samples,
        affect_bits=1,
    )
    print(
        f"MASTER retention={master_validation.get('lsb_retention_ratio')} "
        f"size={master.stat().st_size}",
        flush=True,
    )

    free_bytes = shutil.disk_usage(output_dir).free
    if free_bytes < 2 * 1024**3:
        raise RuntimeError("Less than 2 GiB remains after producing the lossless master")

    delivery_started = time.monotonic()
    subprocess.run(
        build_hv2_delivery_from_master_command(
            ffmpeg_path=get_ffmpeg(),
            master_path=str(master),
            output_path=str(delivery),
        ),
        check=True,
        timeout=1800,
    )
    delivery_validation = validate_hv2_delivery(
        original_path=str(source),
        output_path=str(delivery),
        sample_indices=sample_indices,
        intended_samples=intended_samples,
        affect_bits=1,
    )

    report = {
        "experiment": "HV2 option 3 — lossless laboratory master plus H.264 delivery",
        "source": str(source),
        "parameters": {
            "mode": "cloak",
            "intensity": 0.8,
            "target_bias": 0.35,
            "dark_threshold": 64,
            "affect_bits": 1,
            "seed": 22,
        },
        "master": {
            "path": str(master),
            "codec": "FFV1 lossless, BGR0",
            **master_validation,
        },
        "delivery": {
            "path": str(delivery),
            "codec": "H.264, CRF 18, yuv420p",
            **delivery_validation,
        },
        "timing_sec": {
            "delivery_transcode": round(time.monotonic() - delivery_started, 3),
            "total": round(time.monotonic() - started, 3),
        },
    }
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(json.dumps(report, indent=2, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
