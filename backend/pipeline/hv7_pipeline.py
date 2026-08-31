"""CPU-only, audio-only media pipeline for Hide Video 7."""

from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Callable, Dict

from backend.audio.hv7_audio import build_hv7_audio_config
from backend.audio.transform_registry import apply_audio_profile
from backend.core.audio_media_io import (
    build_ab_layout,
    extract_audio_pcm,
    mux_transformed_audio,
    validate_audio_result,
)
from backend.core.job_manager import Job, job_manager
from backend.core.metadata_cleaner import (
    metadata_processing_report,
    metadata_processing_succeeded,
    process_metadata,
)
from backend.core.metadata_profiles import metadata_options_from_config


def run_hv7_pipeline(
    job: Job,
    media_path: str,
    progress: Callable[[float, str], None],
    manage_job_lifecycle: bool = True,
) -> Dict:
    config = job.config
    media_kind = (
        "audio"
        if Path(media_path).suffix.lower() in {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg"}
        else "video"
    )
    output_path = Path(job.output_video_path)
    try:
        progress(0, "Inspecionando o áudio")
        audio_config = build_hv7_audio_config(config)
        profile = audio_config.pop("resolved")
        with TemporaryDirectory(prefix="hv7-", dir=job.job_dir) as directory:
            work = Path(directory)
            reference = work / "reference.wav"
            transformed = work / "transformed.wav"
            encoded_audio = work / "audio.m4a"

            progress(8, "Preparando o áudio")
            extract_audio_pcm(Path(media_path), reference)
            progress(20, "Aplicando o perfil de áudio")
            evidence = apply_audio_profile(
                reference,
                transformed,
                profile,
                seed=config.get("hv7_seed"),
            )

            ab_manifest = None
            if config.get("hv7_ab_enabled", False):
                progress(70, "Criando comparação A/B explícita")
                ab_manifest = build_ab_layout(
                    reference,
                    transformed,
                    encoded_audio,
                    str(config.get("hv7_ab_layout", "dual_track")),
                )
                ab_manifest["seed"] = config.get("hv7_seed")
            else:
                encoded_audio = transformed

            progress(82, "Gravando o resultado")
            mux_transformed_audio(Path(media_path), encoded_audio, output_path)

        metadata_result = {"enabled": False}
        metadata_options = metadata_options_from_config(
            config, prefix="hv7_", default_mode="preserve"
        )
        mode = metadata_options["mode"]
        if mode != "preserve":
            progress(90, "Processando informações do arquivo")
            temporary = output_path.with_suffix(".metadata.mp4")
            try:
                metadata_evidence = process_metadata(
                    str(output_path),
                    str(temporary),
                    **metadata_options,
                )
                if not metadata_processing_succeeded(metadata_evidence):
                    raise ValueError("metadata_processing_failed")
                temporary.replace(output_path)
                metadata_result = {
                    "enabled": True,
                    **metadata_processing_report(metadata_evidence, mode),
                }
            finally:
                temporary.unlink(missing_ok=True)

        progress(96, "Validando o áudio")
        validation = validate_audio_result(Path(media_path), output_path)
        results = {
            "hide_mode": "hide_video_7",
            "media_kind": media_kind,
            "contract_version": 1,
            "hv7": {
                "execution": {"cpu_only": True, "device": "cpu"},
                "visual_processing": False,
                "audio": {**audio_config, **evidence},
                "ab_manifest": ab_manifest,
            },
            "validation": validation,
            "metadata": metadata_result,
            "output_video": str(output_path),
        }
        progress(100, "Áudio pronto")
        if manage_job_lifecycle:
            job_manager.mark_completed(job.job_id, results)
        return results
    except Exception:
        output_path.unlink(missing_ok=True)
        raise
