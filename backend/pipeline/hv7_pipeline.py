"""Protect and edit HV7 videos before atomically finalizing their 5.1 audio."""

from copy import copy
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import Callable, Dict, Optional

from backend.audio.hide_audio_51 import apply_hide_audio_51
from backend.core.audio_media_io import probe_media, run_ffmpeg
from backend.core.ffmpeg_path import get_ffmpeg
from backend.core.job_manager import Job, job_manager
from backend.core.video_io import get_video_info
from backend.video_variations.pipeline import package_variation_artifacts, run_hv2_variations


def _normalize_visual_audio(source: Path, destination: Path, *, audio_only: bool = False) -> Optional[Path]:
    """Keep HV2's shortest-stream mux from truncating an HV7 picture.

    Pad the soundtrack losslessly beyond the picture before visual processing.
    This also covers edits that change picture speed but keep source audio.
    The source upload is never modified; generated edit intermediates may be
    normalized atomically in place. Silent sources need no preparation.
    Primary-video preparation writes audio only, so its original container and
    codec never need remuxing. Edited intermediates are already H.264/MP4.
    """
    facts = probe_media(source)
    if not any(stream.get("codec_type") == "audio" for stream in facts.get("streams", [])):
        return None if audio_only else source
    video = next(stream for stream in facts["streams"] if stream.get("codec_type") == "video")
    duration = float(video.get("duration") or facts.get("format", {}).get("duration") or 0)
    if duration <= 0:
        raise ValueError("video_duration_missing")
    # -shortest also sees the video encoder's delayed B frames. An exact-length
    # audio input can still stop it before those frames flush. Supply a bounded
    # silent guard tail; the validated finalizer later trims to picture duration.
    fps = float(get_video_info(str(source))["fps"])
    audio_duration = duration + max(1.0, 3.0 / fps)
    with NamedTemporaryFile(prefix=".hv7-soundtrack-", suffix=destination.suffix, dir=destination.parent, delete=False) as handle:
        temporary = Path(handle.name)
    try:
        run_ffmpeg([
            get_ffmpeg(), "-v", "error", "-i", str(source),
            *([] if audio_only else ["-map", "0:v:0", "-c:v", "copy"]),
            "-map", "0:a:0",
            "-af", f"aresample=48000:async=1:first_pts=0,apad,atrim=duration={audio_duration:.6f},asetpts=N/SR/TB",
            "-c:a", "alac", "-y", str(temporary),
        ], timeout_seconds=7200)
        temporary.replace(destination)
        return destination
    finally:
        temporary.unlink(missing_ok=True)


def run_hv7_pipeline(
    job: Job,
    media_path: str,
    progress: Callable[[float, str], None],
    manage_job_lifecycle: bool = True,
) -> Dict:
    """Reuse HV2 protection, then finalize only successful edited outputs."""
    # Input staging owns resolution and authorization; this private path never
    # comes from the request. Fail before expensive video work when unavailable.
    audio_path = Path(job.config.get("_hv7_audio_path") or "")
    if not audio_path.is_file():
        raise ValueError("hv7_audio_file_missing")

    # Import lazily because the public orchestrator dispatches HV7 here. A
    # shallow job copy shares output locations but not its public configuration.
    from backend.pipeline.orchestrator import run_pipeline

    base_job = copy(job)
    base_job.config = {
        **job.config,
        "hide_mode": "hide_video_2",
        "hv2_variation_mode": "none",
    }
    has_variations = job.config.get("hv2_variation_mode", "none") != "none"
    base_end = 60 if has_variations else 90
    with TemporaryDirectory(prefix="hv7-visual-", dir=job.job_dir) as directory:
        prepared_audio = _normalize_visual_audio(
            Path(media_path), Path(directory) / "soundtrack.m4a", audio_only=True,
        )
        # Keep both decoding and delivery validation on the original picture;
        # only the mux's secondary audio input uses the prepared soundtrack.
        base_job.config["_prepared_audio_path"] = str(prepared_audio) if prepared_audio else None
        base_results = run_pipeline(
            base_job, media_path,
            progress_callback=lambda pct, message: progress(pct * base_end / 100, message),
            manage_job_lifecycle=False,
        )
    results = run_hv2_variations(
        job, base_results,
        lambda pct, message: progress(60 + (max(pct, 60) - 60) * 0.75, message),
        output_module="hv7", defer_packaging=True,
        prepare_intermediate=lambda path: _normalize_visual_audio(path, path),
    )
    base_path = Path(results.get("output_video") or job.output_video_path)
    gain_mode = job.config.get("hv7_lfe_gain_mode", "attenuated")
    progress(91, "Aplicando Hide Audio ao vídeo-base")
    # The finalizer validates the temporary before replacing the base. A base
    # failure aborts publication without erasing successful visual artifacts.
    base_audio = apply_hide_audio_51(base_path, audio_path, base_path, gain_mode=gain_mode)

    settled = results.get("variations", [])
    successful = [item for item in settled if item.get("state") == "completed"]
    for offset, item in enumerate(successful, start=1):
        path = Path(item["_path"])
        progress(91 + 7 * offset / len(successful), f"Aplicando Hide Audio à variação {item['index']}")
        try:
            item["hide_audio"] = apply_hide_audio_51(path, audio_path, path, gain_mode=gain_mode)
        except Exception as exc:
            # This output is not a valid HV7 download. Leave every other base
            # and successful variation untouched and continue later variations.
            path.unlink(missing_ok=True)
            item.update(
                state="failed",
                error="hide_audio_processing_failed",
                validation={"status": "failed"},
                admin_diagnostics={
                    **item.get("admin_diagnostics", {}),
                    "hide_audio_error": str(exc),
                },
            )

    if settled:
        completed = sum(item.get("state") == "completed" for item in settled)
        failed = len(settled) - completed
        results["variation_summary"] = {
            "state": "completed" if failed == 0 else "failed" if completed == 0 else "partial_success",
            "requested": len(settled), "completed": completed, "failed": failed,
        }
    results.update(
        hide_mode="hide_video_7",
        media_kind="video",
        contract_version=1,
        hv7={
            "execution": {
                "cpu_only": not results.get("gpu_acceleration_used", False),
                "device": "gpu" if results.get("gpu_acceleration_used", False) else "cpu",
                **{key: results[key] for key in (
                    "video_encoder", "gpu_acceleration_requested", "gpu_acceleration_used", "video_encoder_fallback",
                ) if key in results},
            },
            "visual_processing": True,
            "video_stream_copy": True,
            "audio": base_audio,
        },
    )
    if settled:
        results = package_variation_artifacts(job, results, output_module="hv7")
    progress(100, "HV7 concluído")
    if manage_job_lifecycle:
        records = results.pop("_artifact_records", [])
        job_manager.register_artifacts(job.job_id, records)
        job_manager.mark_completed(job.job_id, results)
    elif "_artifact_records" in results:
        results["artifacts"] = results.pop("_artifact_records")
    return results
