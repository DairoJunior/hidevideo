"""Protect and edit HV7 videos before atomically finalizing their 5.1 audio."""

from copy import copy
from pathlib import Path
from typing import Callable, Dict

from backend.audio.hide_audio_51 import apply_hide_audio_51
from backend.core.job_manager import Job, job_manager
from backend.video_variations.pipeline import package_variation_artifacts, run_hv2_variations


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
    base_results = run_pipeline(
        base_job, media_path,
        progress_callback=lambda pct, message: progress(pct * base_end / 100, message),
        manage_job_lifecycle=False,
    )
    results = run_hv2_variations(
        job, base_results,
        lambda pct, message: progress(60 + (max(pct, 60) - 60) * 0.75, message),
        output_module="hv7", defer_packaging=True,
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
            "execution": {"cpu_only": True, "device": "cpu"},
            "visual_processing": True,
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
