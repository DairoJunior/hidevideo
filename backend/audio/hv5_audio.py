"""Independent configuration boundary for HV5 audio perturbation."""

from __future__ import annotations

from backend.audio.transform_registry import resolve_audio_profile


def build_hv5_audio_config(config: dict) -> dict:
    """Normalize HV5-owned request fields for the streaming reconstructor."""
    enabled = bool(config.get("hv5_audio_perturb", False))
    raw_modes = str(config.get("hv5_audio_mode", "combined"))
    intensity = float(config.get("hv5_audio_intensity", 0.5))
    try:
        profile = resolve_audio_profile("custom", raw_modes, intensity)
    except ValueError as exc:
        raise ValueError("Unsupported HV5 audio mode") from exc
    return {
        "enabled": enabled,
        "mode": ",".join(profile.modes),
        "intensity": profile.intensity,
        "profile": profile.id,
        "cpu_only": profile.cpu_only,
        "seed": config.get("hv5_audio_seed"),
    }
