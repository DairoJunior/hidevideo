"""Memory-bounded orchestration for Hide Video 5."""

from pathlib import Path
from typing import Callable, Dict

from engine.attacks.hv5_attack import create_hv5_attack
from engine.audio.hv5_audio import build_hv5_audio_config
from engine.core.content_safety import screen_video_content
from engine.core.device import empty_cache
from engine.jobs import Job

# KNOWN GAP (tracked, not accidental), the same one flagged in
# engine/attacks/combined_attack.py: `job_manager` is the web half's singleton
# and this package is meant to hold no database-bound imports — a Runpod worker
# runs it with no credentials at all. HV5 arrived on `main` calling it directly,
# which is the coupling the engine extraction removed from `orchestrator.py` in
# favour of an injectable progress sink.
#
# Imported lazily inside the two call sites below so the module still imports in
# a DB-less container, and so the boundary violation is visible rather than
# spread across the file. Fix this when HV5 gets a Runpod handler: it needs the
# same `progress_sink` parameter `run_pipeline` takes, plus a `blocked`
# operation on the sink.
from engine.core.metadata_cleaner import process_metadata
from engine.core.hv5_visual_noise import hv5_visual_noise_from_config
from engine.core.video_io import get_video_info, has_audio_stream
from engine.pipeline.video_reconstructor import reconstruct_streaming


def validate_hv5_output(input_path: str, output_path: str) -> Dict:
    """Validate that the completed video is nonempty and temporally compatible."""
    output = Path(output_path)
    if not output.is_file() or output.stat().st_size <= 0:
        raise ValueError("output_validation_failed")

    source_info = get_video_info(input_path)
    output_info = get_video_info(output_path)
    if int(output_info.get("total_frames") or 0) <= 0:
        raise ValueError("output_validation_failed")
    if abs(
        float(output_info.get("duration_sec") or 0)
        - float(source_info.get("duration_sec") or 0)
    ) > 1.0:
        raise ValueError("output_validation_failed")
    if has_audio_stream(input_path) != has_audio_stream(output_path):
        raise ValueError("output_validation_failed")
    return output_info


def run_hv5_pipeline(
    job: Job,
    video_path: str,
    progress: Callable[[float, str], None],
    manage_job_lifecycle: bool = True,
) -> Dict:
    """Screen, transform, reconstruct, and validate an HV5 video."""
    config = job.config
    output_path = str(job.output_video_path)
    progress(0, "Validando o vídeo")
    source_info = get_video_info(video_path)

    progress(5, "Removendo informações sensíveis")
    screening = screen_video_content(video_path)
    if screening.blocked:
        results = {
            "terminal_state": "blocked",
            "reason_code": "content_policy_blocked",
            "hide_mode": "hide_video_5",
            "content_screening": {
                "status": "blocked",
                "sampled_frames": screening.sampled_frames,
            },
        }
        if manage_job_lifecycle:
            from backend.core.job_manager import job_manager  # see the note at the top

            job_manager.mark_blocked(job.job_id, "content_policy_blocked")
        return results

    attack = None
    try:
        attack = create_hv5_attack(config)

        visual_noise_config = {
            "enabled": config.get("hv5_visual_noise_enabled", False),
            "type": config.get("hv5_visual_noise_type", "gaussian"),
            "intensity": config.get("hv5_visual_noise_intensity", 0.5),
        }
        audio_perturb_config = build_hv5_audio_config(config)

        def apply_hv5(frame):
            protected = attack.perturb_frames([frame])[0]
            return hv5_visual_noise_from_config(protected, visual_noise_config)

        progress(10, "Inserindo elementos de proteção")
        reconstruct_streaming(
            video_path=video_path,
            output_path=output_path,
            fps=source_info["fps"],
            apply_fn=apply_hv5,
            original_video_path=video_path,
            progress_callback=lambda pct, _message: progress(
                pct, "Inserindo elementos de proteção"
            ),
            progress_base=10,
            progress_range=80,
            audio_perturb_config=audio_perturb_config,
        )

        metadata_result = {"enabled": False}
        if config.get("metadata_clean", True):
            progress(92, "Removendo informações sensíveis")
            metadata_mode = config.get("metadata_mode", "strip")
            metadata_temp = output_path + ".metadata.mp4"
            try:
                success = process_metadata(
                    output_path, metadata_temp, mode=metadata_mode
                )
                if success:
                    Path(metadata_temp).replace(output_path)
                metadata_result = {
                    "enabled": True,
                    "mode": metadata_mode,
                    "success": bool(success),
                }
            finally:
                Path(metadata_temp).unlink(missing_ok=True)

        progress(96, "Finalizando o vídeo")
        output_info = validate_hv5_output(video_path, output_path)
        results = {
            "hide_mode": "hide_video_5",
            "streaming": True,
            "video_info": output_info,
            "content_screening": {
                "status": "allowed",
                "sampled_frames": screening.sampled_frames,
            },
            "hv5": {
                "lsb_mode": config.get("lsb_mode", "cloak"),
                "diversity_intensity": config.get(
                    "hv5_diversity_intensity", 0.3
                ),
                "compression_robust": config.get(
                    "hv5_compression_robust", True
                ),
                "ensemble_profile": config.get(
                    "hv5_ensemble_profile", "balanced"
                ),
                "visual_noise": {
                    "enabled": visual_noise_config["enabled"],
                    "type": visual_noise_config["type"],
                    "intensity": visual_noise_config["intensity"],
                },
                "audio": {
                    "enabled": audio_perturb_config["enabled"],
                    "mode": audio_perturb_config["mode"],
                    "intensity": audio_perturb_config["intensity"],
                },
            },
            "metadata": metadata_result,
            "output_video": output_path,
        }
        progress(100, "Vídeo pronto")
        if manage_job_lifecycle:
            from backend.core.job_manager import job_manager  # see the note at the top

            job_manager.mark_completed(job.job_id, results)
        return results
    except Exception:
        Path(output_path).unlink(missing_ok=True)
        raise
    finally:
        if attack is not None:
            attack.close()
            del attack
        empty_cache()
