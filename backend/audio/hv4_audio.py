"""HV4-owned audio perturbation contract.

HV4 intentionally has its own public fields and normalization boundary.  The
low-level CPU transforms remain shared infrastructure so fixes to signal
safety apply consistently without coupling HV4 to HV2's UI or request state.
"""

from __future__ import annotations

from backend.audio.transform_registry import resolve_audio_profile


def build_hv4_audio_config(config: dict) -> dict:
    """Validate and normalize only the fields owned by Hide Video 4."""
    enabled = bool(config.get("hv4_audio_enabled", False))
    raw_modes = str(config.get("hv4_audio_mode", "combined"))
    intensity = float(config.get("hv4_audio_intensity", 0.5))
    try:
        profile = resolve_audio_profile("custom", raw_modes, intensity)
    except ValueError as exc:
        raise ValueError("Unsupported HV4 audio mode") from exc
    return {
        "enabled": enabled,
        "mode": ",".join(profile.modes),
        "intensity": profile.intensity,
        "profile": profile.id,
        "cpu_only": profile.cpu_only,
        "seed": config.get("hv4_audio_seed"),
    }
