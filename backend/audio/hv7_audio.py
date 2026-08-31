"""CPU-only audio configuration owned by Hide Video 7."""

from backend.audio.transform_registry import resolve_audio_profile


def build_hv7_audio_config(config: dict) -> dict:
    profile = resolve_audio_profile(
        str(config.get("hv7_audio_profile", "balanced")),
        custom_modes=str(config.get("hv7_audio_modes", "")),
        intensity=float(config.get("hv7_audio_intensity", 0.35)),
    )
    return {
        "enabled": True,
        "profile": profile.id,
        "modes": list(profile.modes),
        "mode": ",".join(profile.modes),
        "intensity": profile.intensity,
        "cpu_only": True,
        "seed": config.get("hv7_seed"),
        "resolved": profile,
    }
