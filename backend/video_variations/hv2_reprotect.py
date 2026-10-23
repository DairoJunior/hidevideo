"""Lightweight HV2 reapplication after a visual variation edit."""

from pathlib import Path
import shutil

from backend.attacks.lsb_attack import LSBAttack
from backend.core.hv2_signature import SignatureTransform
from backend.core.metadata_cleaner import (
    metadata_processing_report,
    metadata_processing_succeeded,
    process_metadata,
)
from backend.core.video_io import get_video_info
from backend.pipeline.hv2_delivery import reconstruct_hv2_streaming
from backend.pipeline.perturbation_engine import create_attack


def reapply_hv2(source: Path, destination: Path, config: dict, progress_callback=None) -> dict:
    """Reapply selected task protections before LSB and the robust signature."""
    source = Path(source)
    destination = Path(destination)
    info = get_video_info(str(source))
    lsb_seed = config.get("lsb_seed", config.get("_hv2_variation_seed"))
    if lsb_seed is not None:
        # Persisted variation seeds use a wider range than NumPy's legacy
        # RandomState accepts. Preserve determinism at that narrow boundary.
        lsb_seed = int(lsb_seed) % 2**32
    attack = LSBAttack(
        mode=config.get("lsb_mode", "cloak"),
        intensity=config.get("lsb_intensity", 0.8),
        affect_bits=config.get("lsb_affect_bits", 1),
        seed=lsb_seed,
    )
    profile_name = config.get("hv2_robustness", "classic")
    signature = SignatureTransform(profile_name) if profile_name != "classic" else None
    selected = [
        module for option, module in (("ocr_attack", "anti_ocr"), ("face_attack", "anti_face"))
        if config.get(option)
    ]
    processor = create_attack({
        **config, "hide_mode": "hide_video_1", "target_model": "both",
        "lambda_yolo": 0.0, "lambda_clip": 0.0,
    }) if selected else None
    executed = []

    def record(*modules):
        for module in modules:
            if module not in executed:
                executed.append(module)

    def transform(frame):
        if processor is not None:
            frame = processor.perturb_frames([frame])[0]
            record(*selected)
        protected = attack.perturb_frames([frame])[0]
        record("lsb")
        if signature:
            protected = signature(protected)
            record("robust_signature")
        return protected

    video_encoder_metadata = {}
    _, intended_samples, sample_indices = reconstruct_hv2_streaming(
        video_path=str(source),
        output_path=str(destination),
        fps=info["fps"],
        apply_fn=transform,
        original_video_path=str(source),
        progress_callback=progress_callback,
        progress_base=0,
        progress_range=92,
        audio_perturb_config=None,
        video_profile="h264_signature_v1" if signature else "h264",
        encoder_metadata_out=video_encoder_metadata,
    )

    metadata_result = {"enabled": False}
    if config.get("metadata_clean", True):
        mode = config.get("metadata_mode", "strip")
        temp = destination.with_name(destination.name + ".metadata.mp4")
        try:
            evidence = process_metadata(
                str(destination), str(temp), mode=mode,
                seed=config.get("metadata_seed"),
                include_location=bool(config.get("metadata_include_location", False)),
            )
            if metadata_processing_succeeded(evidence):
                shutil.move(str(temp), str(destination))
            metadata_result = {
                "enabled": True,
                **metadata_processing_report(evidence, mode),
            }
        finally:
            temp.unlink(missing_ok=True)

    return {
        **video_encoder_metadata,
        "output_path": str(destination),
        "intended_samples": intended_samples,
        "sample_indices": sample_indices,
        "affect_bits": config.get("lsb_affect_bits", 1),
        "metadata": metadata_result,
        "signature_profile": profile_name if signature else None,
        "module_execution": {
            "requested": [
                *selected, "lsb", *(["robust_signature"] if signature else []),
                *(["metadata"] if config.get("metadata_clean", True) else []),
            ],
            "executed": [
                *executed,
                *(["metadata"] if metadata_processing_succeeded(metadata_result) else []),
            ],
        },
    }
