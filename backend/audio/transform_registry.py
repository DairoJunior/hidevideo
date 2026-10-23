"""Closed CPU audio transform registry shared by media-lab modules."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, Optional, Tuple


@dataclass(frozen=True)
class AudioTransformSpec:
    id: str
    admin_name: str
    user_name: str
    cpu_only: bool = True
    supports_multichannel: bool = True


@dataclass(frozen=True)
class ResolvedAudioProfile:
    id: str
    modes: Tuple[str, ...]
    intensity: float
    cpu_only: bool = True


TRANSFORMS: Dict[str, AudioTransformSpec] = {
    "noise": AudioTransformSpec("noise", "High-frequency noise", "Textura sutil"),
    "jitter": AudioTransformSpec("jitter", "Time-domain jitter", "Variação temporal"),
    "psycho": AudioTransformSpec("psycho", "Psychoacoustic masking", "Mascaramento suave"),
    "pitch": AudioTransformSpec("pitch", "Pitch micro-shift", "Microvariação de tom"),
    "formant": AudioTransformSpec("formant", "Formant perturbation", "Variação de ressonância"),
    "notch": AudioTransformSpec("notch", "Spectral notch", "Ajuste espectral"),
    "room": AudioTransformSpec("room", "Synthetic room response", "Ambiente simulado"),
    "phase": AudioTransformSpec("phase", "Phase randomization", "Variação de fase"),
    "quantize": AudioTransformSpec("quantize", "Non-uniform quantization", "Quantização adaptativa"),
    "dither": AudioTransformSpec("dither", "Psychoacoustic dithering", "Dithering suave"),
}

PROFILE_MODES = {
    "gentle": ("psycho",),
    "balanced": ("noise", "jitter", "psycho"),
    "complete": (
        "noise", "jitter", "psycho", "pitch", "formant", "notch", "room",
        "phase", "quantize", "dither",
    ),
}
PROFILE_INTENSITIES = {"gentle": 0.2, "balanced": 0.35, "complete": 0.5}
PROFILE_ALIASES = {
    "soft": "gentle",
    "suave": "gentle",
    "equilibrado": "balanced",
    "completo": "complete",
}


def normalize_audio_modes(modes: Iterable[str]) -> Tuple[str, ...]:
    """Expand legacy aggregate modes, validate, and deduplicate stably."""
    expanded = []
    for raw_mode in modes:
        mode = str(raw_mode).strip()
        if not mode:
            continue
        if mode == "combined":
            expanded.extend(("noise", "jitter"))
        elif mode == "all":
            expanded.extend(PROFILE_MODES["complete"])
        else:
            expanded.append(mode)
    unknown = [mode for mode in expanded if mode not in TRANSFORMS]
    if unknown:
        raise ValueError("unsupported_audio_transform")
    normalized = tuple(dict.fromkeys(expanded))
    if not normalized:
        raise ValueError("unsupported_audio_transform")
    return normalized


def resolve_audio_profile(
    profile: str,
    custom_modes: str = "",
    intensity: Optional[float] = None,
) -> ResolvedAudioProfile:
    """Resolve a server-owned profile into an executable CPU chain."""
    profile_id = PROFILE_ALIASES.get(str(profile), str(profile))
    if profile_id == "custom":
        modes = normalize_audio_modes(str(custom_modes).split(","))
        resolved_intensity = 0.35 if intensity is None else float(intensity)
    elif profile_id in PROFILE_MODES:
        modes = PROFILE_MODES[profile_id]
        resolved_intensity = (
            PROFILE_INTENSITIES[profile_id] if intensity is None else float(intensity)
        )
    else:
        raise ValueError("unsupported_audio_profile")
    if not 0.1 <= resolved_intensity <= 1.0:
        raise ValueError("audio_intensity_out_of_range")
    return ResolvedAudioProfile(
        id=profile_id,
        modes=tuple(modes),
        intensity=resolved_intensity,
        cpu_only=True,
    )


def apply_audio_profile(
    input_wav: Path,
    output_wav: Path,
    profile: ResolvedAudioProfile,
    seed: Optional[int] = None,
) -> dict:
    """Apply one resolved profile by file and return observable evidence."""
    from backend.audio.audio_perturb import AudioPerturber

    perturber = AudioPerturber(
        intensity=profile.intensity,
        mode=",".join(profile.modes),
        seed=seed,
    )
    if not perturber.perturb_audio_file(str(input_wav), str(output_wav)):
        raise ValueError("audio_transform_failed")
    return {
        **perturber.last_report,
        "profile": profile.id,
        "modes": list(profile.modes),
        "intensity": profile.intensity,
        "cpu_only": True,
        "seed": seed,
    }
