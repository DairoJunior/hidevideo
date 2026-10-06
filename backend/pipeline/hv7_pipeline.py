"""Finalize protected HV7 videos with Hide Audio after visual variations."""

from pathlib import Path

from backend.audio.hide_audio_51 import apply_hide_audio_51
from backend.core.job_manager import job_manager
from backend.video_variations.pipeline import (
    package_variation_artifacts,
    run_hv2_variations,
)


def _summary_for(variations: list, requested: int) -> dict:
    completed = sum(item.get("state") == "completed" for item in variations)
    failed = requested - completed
    state = "completed" if failed == 0 else "failed" if completed == 0 else "partial_success"
    return {
        "state": state,
        "requested": requested,
        "completed": completed,
        "failed": failed,
    }


def complete_hv7_job(
    job,
    base_results: dict,
    progress,
    manage_job_lifecycle: bool = True,
) -> dict:
    """Run edits/reprotection first, then apply Hide Audio to every success."""
    results = run_hv2_variations(
        job,
        base_results,
        progress,
        output_module="hv7",
        defer_packaging=True,
    )
    audio_path = Path(job.config.get("_hv7_audio_path", ""))
    if not audio_path.is_file():
        raise ValueError("hv7_audio_file_missing")
    gain_mode = job.config.get("hv7_lfe_gain_mode", "attenuated")
    base_path = Path(results.get("output_video") or job.output_video_path)

    progress(91, "Aplicando Hide Audio ao vídeo-base")
    base_audio = apply_hide_audio_51(base_path, audio_path, base_path, gain_mode)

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
            item["hide_audio"] = apply_hide_audio_51(
                path, audio_path, path, gain_mode,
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
            "audio": {"gain_mode": gain_mode, **base_audio},
        },
    )
    if variations:
        results = package_variation_artifacts(job, results, "hv7")

    progress(100, "HV7 concluído")
    if manage_job_lifecycle:
        records = results.pop("_artifact_records", [])
        job_manager.register_artifacts(job.job_id, records)
        job_manager.mark_completed(job.job_id, results)
    elif "_artifact_records" in results:
        results["artifacts"] = results.pop("_artifact_records")
    return results
