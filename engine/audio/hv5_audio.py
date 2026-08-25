"""Independent configuration boundary for HV5 audio perturbation."""

from __future__ import annotations


HV5_AUDIO_MODES = {
    "noise", "jitter", "combined", "psycho", "pitch", "formant", "notch",
    "room",
}


def build_hv5_audio_config(config: dict) -> dict:
    """Normalize HV5-owned request fields for the streaming reconstructor."""
    enabled = bool(config.get("hv5_audio_perturb", False))
    raw_modes = str(config.get("hv5_audio_mode", "combined"))
    modes = [mode.strip() for mode in raw_modes.split(",") if mode.strip()]
    if modes == ["all"]:
        modes = [
            "noise", "jitter", "psycho", "pitch", "formant", "notch", "room"
        ]
    if not modes or any(mode not in HV5_AUDIO_MODES for mode in modes):
        raise ValueError("Unsupported HV5 audio mode")
    intensity = float(config.get("hv5_audio_intensity", 0.5))
    if not 0.1 <= intensity <= 1.0:
        raise ValueError("HV5 audio intensity must be between 0.1 and 1.0")
    return {
        "enabled": enabled,
        "mode": ",".join(modes),
        "intensity": intensity,
    }
