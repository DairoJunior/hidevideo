"""Memory-bounded pipeline owned by Hide Video 6."""

from pathlib import Path
from typing import Callable, Dict

from backend.attacks.hv6_attack import create_hv6_attack
from backend.audio.hv6_audio import build_hv6_audio_config
from backend.core.hv6_visual import hv6_visual_from_config
from backend.core.job_manager import Job, job_manager
from backend.core.metadata_cleaner import (
    metadata_processing_report,
    metadata_processing_succeeded,
    process_metadata,
)
from backend.core.video_io import get_video_info, has_audio_stream
from backend.pipeline.video_reconstructor import reconstruct_streaming


def validate_hv6_output(input_path: str, output_path: str) -> Dict:
    output = Path(output_path)
    if not output.is_file() or output.stat().st_size <= 0:
        raise ValueError("output_validation_failed")
    source_info = get_video_info(input_path)
    output_info = get_video_info(output_path)
    if int(output_info.get("total_frames") or 0) <= 0 or float(output_info.get("duration_sec") or 0) <= 0:
        raise ValueError("output_validation_failed")
    if abs(float(output_info["duration_sec"]) - float(source_info.get("duration_sec") or 0)) > 1.0:
        raise ValueError("output_validation_failed")
    if has_audio_stream(input_path) != has_audio_stream(output_path):
        raise ValueError("output_validation_failed")
    return output_info


def run_hv6_pipeline(
    job: Job,
    video_path: str,
    progress: Callable[[float, str], None],
    manage_job_lifecycle: bool = True,
) -> Dict:
    config = job.config
    output_path = str(job.output_video_path)
    attack = None
    try:
        progress(0, "Validando o vídeo")
        source_info = get_video_info(video_path)
        attack = create_hv6_attack(config)
        audio_config = build_hv6_audio_config(config)

        def apply_hv6(frame):
            protected = attack.perturb_frame(frame)
            return hv6_visual_from_config(protected, config)

        progress(8, "Aplicando proteção visual")
        reconstruct_streaming(
            video_path=video_path,
            output_path=output_path,
            fps=source_info["fps"],
            apply_fn=apply_hv6,
            original_video_path=video_path,
            progress_callback=lambda pct, _message: progress(pct, "Aplicando proteção visual"),
            progress_base=8,
            progress_range=82,
            audio_perturb_config=audio_config,
        )

        metadata_result = {"enabled": False}
        if config.get("hv6_metadata_enabled", True):
            progress(92, "Protegendo informações do arquivo")
            mode = config.get("hv6_metadata_mode", "strip")
            temporary = output_path + ".metadata.mp4"
            try:
                evidence = process_metadata(
                    output_path,
                    temporary,
                    mode=mode,
                    seed=config.get("hv6_metadata_seed"),
                    include_location=bool(
                        config.get("hv6_metadata_include_location", False)
                    ),
                )
                if not metadata_processing_succeeded(evidence):
                    raise ValueError("metadata_processing_failed")
                Path(temporary).replace(output_path)
                metadata_result = {
                    "enabled": True,
                    **metadata_processing_report(evidence, mode),
                }
            finally:
                Path(temporary).unlink(missing_ok=True)

        progress(97, "Validando o resultado")
        output_info = validate_hv6_output(video_path, output_path)
        results = {
            "hide_mode": "hide_video_6",
            "streaming": True,
            "video_info": output_info,
            "hv6": {
                "execution": {"cpu_only": True, "device": "cpu"},
                "strategy": config.get("hv6_strategy", "hybrid"),
                "strength": config.get("hv6_strength", "balanced"),
                "fallback_global_light": bool(attack.fallback_used),
                "face_detection": attack.diagnostics(),
                "targets": {
                    "face": bool(config.get("hv6_face_enabled", True)),
                    "ocr": bool(config.get("hv6_ocr_enabled", True)),
                    "content": bool(config.get("hv6_content_enabled", True)),
                    "hash": bool(config.get("hv6_hash_enabled", True)),
                },
                "audio": audio_config,
            },
            "metadata": metadata_result,
            "output_video": output_path,
        }
        progress(100, "Vídeo pronto")
        if manage_job_lifecycle:
            job_manager.mark_completed(job.job_id, results)
        return results
    except Exception:
        Path(output_path).unlink(missing_ok=True)
        raise
    finally:
        if attack is not None:
            attack.close()
