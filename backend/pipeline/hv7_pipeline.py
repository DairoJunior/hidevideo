"""Finalize protected HV7 videos with Hide Audio after visual variations."""

from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Optional

from backend.audio.hide_audio_51 import apply_hide_audio_51
from backend.core.audio_media_io import probe_media, run_ffmpeg
from backend.core.ffmpeg_path import get_ffmpeg
from backend.core.job_manager import job_manager
from backend.core.video_io import get_video_info
from backend.models.optional_validation import attach_optional_model_validation
from backend.video_variations.pipeline import (
    attach_delivery_status,
    package_variation_artifacts,
    run_hv2_variations,
)


def normalize_hv7_visual_audio(
    source: Path, destination: Path, *, audio_only: bool = False,
) -> Optional[Path]:
    """Pad the source soundtrack so shortest-stream muxing cannot cut video."""
    facts = probe_media(source)
    if not any(stream.get("codec_type") == "audio" for stream in facts.get("streams", [])):
        return None if audio_only else source
    video = next(stream for stream in facts["streams"] if stream.get("codec_type") == "video")
    duration = float(video.get("duration") or facts.get("format", {}).get("duration") or 0)
    if duration <= 0:
        raise ValueError("video_duration_missing")
    fps = float(get_video_info(str(source))["fps"])
    audio_duration = duration + max(1.0, 3.0 / fps)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        prefix=".hv7-soundtrack-", suffix=destination.suffix,
        dir=destination.parent, delete=False,
    ) as handle:
        temporary = Path(handle.name)
    try:
        run_ffmpeg([
            get_ffmpeg(), "-v", "error", "-i", str(source),
            *([] if audio_only else ["-map", "0:v:0", "-c:v", "copy"]),
            "-map", "0:a:0",
            "-af", (
                "aresample=48000:async=1:first_pts=0,apad,"
                f"atrim=duration={audio_duration:.6f},asetpts=N/SR/TB"
            ),
            "-c:a", "alac", "-y", str(temporary),
        ], timeout_seconds=7200)
        temporary.replace(destination)
        return destination
    finally:
        temporary.unlink(missing_ok=True)


def _summary_for(variations: list, requested: int) -> dict:
    completed = sum(item.get("state") == "completed" for item in variations)
    failed = requested - completed
    verification_ok = {"verified", "degraded"}
    validation_failed = sum(
        item.get("state") == "completed"
        and item.get("validation", {}).get("status") not in verification_ok
        for item in variations
    )
    metadata_failed = sum(
        item.get("state") == "completed"
        and item.get("metadata", {}).get("enabled") is True
        and item.get("metadata", {}).get("success") is False
        for item in variations
    )
    if completed == 0:
        state = "failed"
    elif failed or validation_failed or metadata_failed:
        state = "partial_success"
    else:
        state = "completed"
    return {
        "state": state,
        "requested": requested,
        "completed": completed,
        "failed": failed,
        "validation_failed": validation_failed,
        "metadata_failed": metadata_failed,
    }


def _apply_hide_audio(path: Path, audio_path: Path, *, gain_db, gain_mode: str) -> dict:
    """Use the numeric contract for new jobs and retain legacy-job support."""
    if gain_db is not None:
        return apply_hide_audio_51(path, audio_path, path, gain_db=gain_db)
    return apply_hide_audio_51(path, audio_path, path, gain_mode=gain_mode)


def complete_hv7_job(
    job,
    base_results: dict,
    progress,
    manage_job_lifecycle: bool = True,
    source_path=None,
) -> dict:
    """Run edits/reprotection first, then apply Hide Audio to every success."""
    def variation_progress(percent, message):
        # Leave the final 10% for Hide Audio and packaging.  The variation
        # pipeline normally reports through 98%, which would otherwise make
        # HV7 progress move backwards when audio finalization starts at 91%.
        progress(min(90, float(percent)), message)

    results = run_hv2_variations(
        job,
        base_results,
        variation_progress,
        output_module="hv7",
        defer_packaging=True,
        prepare_intermediate=lambda path: normalize_hv7_visual_audio(path, path),
    )
    audio_path = Path(job.config.get("_hv7_audio_path", ""))
    if not audio_path.is_file():
        raise ValueError("hv7_audio_file_missing")
    gain_mode = job.config.get("hv7_lfe_gain_mode", "attenuated")
    gain_db = job.config.get("hv7_lfe_gain_db")
    base_path = Path(results.get("output_video") or job.output_video_path)

    progress(91, "Aplicando Hide Audio ao vídeo-base")
    base_audio = _apply_hide_audio(
        base_path, audio_path, gain_mode=gain_mode, gain_db=gain_db,
    )

    variations = results.get("variations", [])
    requested = int(results.get("variation_summary", {}).get("requested", len(variations)))
    successful = [item for item in variations if item.get("state") == "completed"]
    for offset, item in enumerate(successful, start=1):
        path = Path(item["_path"])
        progress(
            91 + 7 * offset / max(len(successful), 1),
            f"Aplicando Hide Audio à variação {item['index']}",
        )
        try:
            item["hide_audio"] = _apply_hide_audio(
                path, audio_path, gain_mode=gain_mode, gain_db=gain_db,
            )
        except Exception as exc:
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

    if variations:
        results["variation_summary"] = _summary_for(variations, requested)
    results.update(
        hide_mode="hide_video_7",
        hv7={
            "execution": {"cpu_only": True, "device": "cpu"},
            "visual_processing": True,
            "audio": base_audio,
        },
    )
    if variations:
        results = package_variation_artifacts(job, results, "hv7")
    if job.config.get("face_attack") or job.config.get("face_validation"):
        progress(99, "Validando o resultado com o modelo facial independente...")
    results = attach_optional_model_validation(
        results,
        config=job.config,
        source_path=source_path,
    )
    results = attach_delivery_status(results)

    progress(100, "HV7 concluído")
    if manage_job_lifecycle:
        records = results.pop("_artifact_records", [])
        job_manager.register_artifacts(job.job_id, records)
        job_manager.mark_completed(job.job_id, results)
    elif "_artifact_records" in results:
        results["artifacts"] = results.pop("_artifact_records")
    return results
