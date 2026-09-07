#!/usr/bin/env python3
"""Run a small, real-codec acceptance sample through every processing module."""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

import cv2

from backend.core.job_manager import Job
from engine.pipeline.orchestrator import ProgressSink, run_pipeline


MODES = (
    "hide_video_1",
    "hide_video_2",
    "hide_video_3",
    "hide_video_4",
    "hide_image_1",
    "hide_image_2",
)


def make_media(root: Path) -> tuple[Path, Path]:
    video = root / "sample.mp4"
    image = root / "sample.png"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=4:duration=2",
            "-f", "lavfi", "-i", "sine=frequency=880:sample_rate=16000:duration=2",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            "-shortest", str(video),
        ],
        check=True,
    )
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=1",
            "-frames:v", "1", str(image),
        ],
        check=True,
    )
    return video, image


def config_for(mode: str) -> dict:
    config = {
        "hide_mode": mode,
        "quality": "preview",
        "method": "fgsm",
        "steps": 1,
        "batch_size": 2,
        "keyframe_interval": 4,
        "max_classify_frames": 2,
        "metadata_clean": True,
        "metadata_mode": "strip",
    }
    if mode == "hide_video_3":
        config.update(audio_intensity=0.1, audio_mode="noise", lambda_ocr=1.0)
    if mode == "hide_video_4":
        config.update(
            hv4_target_text="teste de seguranca",
            hv4_model="tiny",
            hv4_language="pt",
            hv4_steps=2,
            hv4_epsilon=0.003,
            hv4_lr=0.001,
        )
    if mode == "hide_image_2":
        config.update(
            face_attack=True,
            ocr_attack=True,
            nsfw_attack=True,
            hash_attack=True,
        )
    return config


def validate_output(mode: str, output: Path) -> None:
    if not output.is_file() or output.stat().st_size == 0:
        raise AssertionError(f"{mode}: output ausente ou vazio: {output}")
    if mode.startswith("hide_image"):
        image = cv2.imread(str(output))
        if image is None or image.shape[:2] != (120, 160):
            raise AssertionError(f"{mode}: PNG de saida invalido")
        return
    probe = subprocess.run(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=codec_name,width,height",
            "-of", "json", str(output),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    streams = json.loads(probe.stdout).get("streams", [])
    if not streams or streams[0].get("width") != 160 or streams[0].get("height") != 120:
        raise AssertionError(f"{mode}: video de saida invalido: {probe.stdout}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path)
    args = parser.parse_args()
    base = args.workspace or Path(tempfile.mkdtemp(prefix="hidevideo-real-media-"))
    base.mkdir(parents=True, exist_ok=True)
    video, image = make_media(base)
    report = {"workspace": str(base), "modules": {}}

    for mode in MODES:
        started = time.monotonic()
        job = Job(
            job_id=f"acceptance-{mode}-{uuid.uuid4().hex[:8]}",
            video_id="acceptance",
            config=config_for(mode),
            workspace_root=base / "jobs",
        )
        source = image if mode.startswith("hide_image") else video
        try:
            # This standalone acceptance run has no DB-backed job to update,
            # so use the no-op sink instead of the default JobManagerSink.
            result = run_pipeline(job, str(source), progress_sink=ProgressSink())
            output = Path(result.get("output_image") or result.get("output_video"))
            validate_output(mode, output)
            report["modules"][mode] = {
                "status": "passed",
                "seconds": round(time.monotonic() - started, 2),
                "bytes": output.stat().st_size,
            }
        except Exception as exc:
            report["modules"][mode] = {
                "status": "failed",
                "seconds": round(time.monotonic() - started, 2),
                "error": f"{type(exc).__name__}: {exc}",
            }
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 1

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
